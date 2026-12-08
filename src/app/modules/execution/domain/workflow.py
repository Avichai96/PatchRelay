"""The transition rules of a run; pure, so they are tested without any service."""

from typing import Any
from uuid import UUID

from pydantic import JsonValue

from .events import NewEvent, Transition
from .provider import ProviderRequest, ProviderResponse
from .snapshot import CompletedStep, Operation, RunResult, RunSnapshot, TaskSpec
from .types import EventType, RunStatus, Stage, StageOutcome

STAGES = tuple(Stage)
# The stages that may send the run back to implementing.
REPAIRING_STAGES = frozenset((Stage.CHECKING, Stage.REVIEWING))


class InvalidTransitionError(Exception):
    """Raised when a run is asked to move in a way its state does not allow."""


class Workflow:
    """Decides every status and stage change of a run.

    Each method takes a snapshot and returns the next one with its events.
    """

    def new_run(self, run_id: UUID, task: TaskSpec) -> Transition:
        snapshot = RunSnapshot(
            run_id=run_id,
            task=task,
            status=RunStatus.QUEUED,
            stage=STAGES[0],
            pending_stages=STAGES,
        )
        return self._transition(snapshot, "api", EventType.RUN_QUEUED)

    def claim(
        self, snapshot: RunSnapshot, *, worker_id: str, generation: int
    ) -> Transition:
        """Hand a queued run, or one whose owner stopped, to a worker."""
        self._require(snapshot, RunStatus.QUEUED, RunStatus.RUNNING)
        resumed = bool(
            snapshot.status is RunStatus.RUNNING
            or snapshot.completed_steps
            or snapshot.attempt
        )
        return self._transition(
            self._with(snapshot, status=RunStatus.RUNNING),
            "worker",
            EventType.RUN_CLAIMED,
            data={
                "worker_id": worker_id,
                "generation": generation,
                "resumed": resumed,
            },
        )

    def release(self, snapshot: RunSnapshot, *, worker_id: str) -> Transition:
        """Put a run back in the queue at a safe boundary, as on shutdown."""
        self._require(snapshot, RunStatus.RUNNING)
        return self._transition(
            self._with(snapshot, status=RunStatus.QUEUED),
            "worker",
            EventType.RUN_RELEASED,
            data={"worker_id": worker_id},
        )

    def start_stage(self, snapshot: RunSnapshot) -> Transition:
        """Count an attempt before the call, so a crash still spends the budget."""
        stage = self._current_stage(snapshot)
        if snapshot.attempt >= snapshot.budget.max_stage_attempts:
            return self._fail(snapshot, "stage attempts exhausted")
        attempt = snapshot.attempt + 1
        operation = Operation(
            operation_id=f"{snapshot.run_id}:{stage}:"
            f"{len(snapshot.completed_steps)}:{attempt}",
            stage=stage,
            attempt=attempt,
        )
        return self._transition(
            self._with(snapshot, attempt=attempt, in_flight=operation),
            "worker",
            EventType.STAGE_STARTED,
            data={"operation_id": operation.operation_id},
        )

    def request_for(self, snapshot: RunSnapshot) -> ProviderRequest:
        if snapshot.in_flight is None:
            raise InvalidTransitionError("no stage has started")
        return ProviderRequest(
            operation_id=snapshot.in_flight.operation_id,
            stage=snapshot.in_flight.stage,
            task=snapshot.task,
            plan=snapshot.plan,
            completed_steps=snapshot.completed_steps,
        )

    def finish_stage(
        self, snapshot: RunSnapshot, response: ProviderResponse, *, provider: str
    ) -> Transition:
        stage = self._current_stage(snapshot)
        if snapshot.in_flight is None:
            raise InvalidTransitionError("no stage has started")
        if (
            response.outcome is StageOutcome.CHANGES_NEEDED
            and stage not in REPAIRING_STAGES
        ):
            raise InvalidTransitionError(f"{stage} cannot ask for changes")
        step = CompletedStep(
            stage=stage,
            attempt=snapshot.attempt,
            summary=response.summary,
            provider=provider,
        )
        done = NewEvent(
            type=EventType.STAGE_COMPLETED,
            component="worker",
            stage=stage,
            attempt=snapshot.attempt,
            data={
                "outcome": response.outcome.value,
                "summary": response.summary,
                "provider": provider,
                "usage": response.usage.model_dump(),
            },
        )
        snapshot = self._with(
            snapshot,
            completed_steps=(*snapshot.completed_steps, step),
            plan=response.plan or snapshot.plan,
            in_flight=None,
        )
        match response.outcome:
            case StageOutcome.PASSED:
                after = self._advance(snapshot, stage, response, provider)
            case StageOutcome.CHANGES_NEEDED:
                after = self._repair(snapshot, response)
            case StageOutcome.BLOCKED:
                after = self._block(snapshot, response.summary)
        return Transition(snapshot=after.snapshot, events=(done, *after.events))

    def stage_error(self, snapshot: RunSnapshot, reason: str) -> Transition:
        """Record a failed attempt, and fail the run once none are left."""
        self._current_stage(snapshot)
        errored = NewEvent(
            type=EventType.STAGE_ERRORED,
            component="worker",
            stage=snapshot.stage,
            attempt=snapshot.attempt,
            data={"reason": reason},
        )
        snapshot = self._with(snapshot, in_flight=None)
        if snapshot.attempt < snapshot.budget.max_stage_attempts:
            return Transition(snapshot=snapshot, events=(errored,))
        failed = self._fail(snapshot, reason)
        return Transition(snapshot=failed.snapshot, events=(errored, *failed.events))

    def _advance(
        self,
        snapshot: RunSnapshot,
        stage: Stage,
        response: ProviderResponse,
        provider: str,
    ) -> Transition:
        remaining = STAGES[STAGES.index(stage) + 1 :]
        if remaining:
            advanced = self._with(
                snapshot, stage=remaining[0], attempt=0, pending_stages=remaining
            )
            return Transition(snapshot=advanced, events=())
        result = RunResult(summary=response.summary, provider=provider)
        return self._transition(
            self._with(
                snapshot,
                status=RunStatus.COMPLETED,
                stage=None,
                attempt=0,
                pending_stages=(),
                result=result,
            ),
            "worker",
            EventType.RUN_COMPLETED,
            data=result.model_dump(),
        )

    def _repair(self, snapshot: RunSnapshot, response: ProviderResponse) -> Transition:
        if not snapshot.budget.repairs_remaining:
            return self._block(snapshot, "repair budget exhausted")
        budget = snapshot.budget.model_copy(
            update={"repairs_remaining": snapshot.budget.repairs_remaining - 1}
        )
        repairing = self._with(
            snapshot,
            stage=Stage.IMPLEMENTING,
            attempt=0,
            budget=budget,
            pending_stages=STAGES[STAGES.index(Stage.IMPLEMENTING) :],
        )
        return Transition(snapshot=repairing, events=())

    def _block(self, snapshot: RunSnapshot, reason: str) -> Transition:
        return self._transition(
            self._with(snapshot, status=RunStatus.BLOCKED, in_flight=None),
            "worker",
            EventType.RUN_BLOCKED,
            data={"reason": reason},
        )

    def _fail(self, snapshot: RunSnapshot, reason: str) -> Transition:
        return self._transition(
            self._with(snapshot, status=RunStatus.FAILED, in_flight=None),
            "worker",
            EventType.RUN_FAILED,
            data={"reason": reason},
        )

    def _current_stage(self, snapshot: RunSnapshot) -> Stage:
        self._require(snapshot, RunStatus.RUNNING)
        if snapshot.stage is None:
            raise InvalidTransitionError("the run has no current stage")
        return snapshot.stage

    @staticmethod
    def _require(snapshot: RunSnapshot, *allowed: RunStatus) -> None:
        if snapshot.status not in allowed:
            raise InvalidTransitionError(f"a {snapshot.status} run cannot move")

    @staticmethod
    def _with(snapshot: RunSnapshot, **changes: Any) -> RunSnapshot:
        return snapshot.model_copy(update=changes)

    @staticmethod
    def _transition(
        snapshot: RunSnapshot,
        component: str,
        event_type: EventType,
        *,
        data: dict[str, JsonValue] | None = None,
    ) -> Transition:
        event = NewEvent(
            type=event_type,
            component=component,
            stage=snapshot.stage,
            attempt=snapshot.attempt,
            data=data or {},
        )
        return Transition(snapshot=snapshot, events=(event,))
