"""The transition rules of a run; pure, so they are tested without any service."""

import hashlib
import json
from typing import Any
from uuid import UUID, uuid5

from pydantic import JsonValue

from app.modules.execution.domain.constants import (
    CHANGING_STAGES,
    MAX_DIFF_CHARS,
    STAGES,
    SUPPORTED_POLICY_VERSIONS,
    TRUNCATED,
)
from app.modules.execution.domain.events import NewEvent, Transition
from app.modules.execution.domain.result import StageResult
from app.modules.execution.domain.selection import ModelPlan
from app.modules.execution.domain.snapshot import (
    Approval,
    ApprovalRequest,
    Budget,
    CompletedOperation,
    CompletedStep,
    Operation,
    RunResult,
    RunSnapshot,
    TaskSpec,
    Verdict,
)
from app.modules.execution.domain.types import (
    Decision,
    EventType,
    OperationKind,
    RunStatus,
    Stage,
    StageOutcome,
)


class InvalidTransitionError(Exception):
    """Raised when a run is asked to move in a way its state does not allow."""


class Workflow:
    """Decides every status and stage change of a run.

    Each method takes a snapshot and returns the next one with its events.
    """

    def new_run(
        self, run_id: UUID, task: TaskSpec, models: ModelPlan | None = None
    ) -> Transition:
        snapshot = RunSnapshot(
            run_id=run_id,
            task=task,
            requested_models=models,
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
        if snapshot.policy_version not in SUPPORTED_POLICY_VERSIONS:
            raise InvalidTransitionError(
                f"policy {snapshot.policy_version} is not supported by this code"
            )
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

    def hand_off(
        self,
        snapshot: RunSnapshot,
        *,
        package_hash: str,
        models: ModelPlan | None,
        actor: str,
    ) -> Transition:
        """Reopen a queued or blocked run for new models at the stage it stopped on.

        The budget stays as it was. New models replace the request and clear the
        pinned plan, so the next stage resolves and pins them again.
        """
        self._require(snapshot, RunStatus.QUEUED, RunStatus.BLOCKED)
        changes: dict[str, Any] = {
            "handoffs": (*snapshot.handoffs, package_hash),
            "status": RunStatus.QUEUED,
            "attempt": 0,
            "in_flight": None,
        }
        if models is not None:
            changes |= {"requested_models": models, "models": None}
        before = snapshot.models.stages if snapshot.models else {}
        return self._transition(
            self._with(snapshot, **changes),
            "api",
            EventType.RUN_HANDED_OFF,
            data={
                "package_hash": package_hash,
                "actor": actor,
                "from_status": snapshot.status.value,
                "from_models": [*sorted({s.label() for s in before.values()})],
                "new_models": models is not None,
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

    def finish_stage(
        self, snapshot: RunSnapshot, result: StageResult, *, provider: str
    ) -> Transition:
        stage = self._current_stage(snapshot)
        if snapshot.in_flight is None:
            raise InvalidTransitionError("no stage has started")
        if (
            result.outcome is StageOutcome.CHANGES_NEEDED
            and stage not in CHANGING_STAGES
        ):
            raise InvalidTransitionError(f"{stage} cannot ask for changes")
        done = NewEvent(
            type=EventType.STAGE_COMPLETED,
            component="worker",
            stage=stage,
            attempt=snapshot.attempt,
            data=self._evidence(result, provider),
        )
        snapshot = self._record(snapshot, stage, result, provider)
        if result.outcome is StageOutcome.BLOCKED:
            after = self._block(snapshot, result.summary)
        elif snapshot.budget.tokens_remaining <= 0:
            after = self._block(snapshot, "token budget exhausted")
        elif result.outcome is StageOutcome.PASSED:
            after = self._advance(snapshot, stage, result, provider)
        elif stage is Stage.DELIVERING:
            after = self._invalidate(snapshot)
        else:
            after = self._repair(snapshot, result.feedback)
        return Transition(snapshot=after.snapshot, events=(done, *after.events))

    def decide(self, snapshot: RunSnapshot, verdict: Verdict) -> Transition:
        """Apply the owner's answer, only to the exact commit they were shown."""
        self._require(snapshot, RunStatus.WAITING_FOR_APPROVAL)
        request = snapshot.approval_request
        if request is None or request.request_id != verdict.request_id:
            raise InvalidTransitionError("that approval request is not open")
        if request.head_sha != verdict.head_sha:
            raise InvalidTransitionError("the head changed since that request")
        approval = Approval(
            **verdict.model_dump(),
            target=request.target,
            evidence_digest=request.evidence_digest,
        )
        snapshot = self._with(snapshot, approvals=(*snapshot.approvals, approval))
        data: dict[str, JsonValue] = {
            "request_id": str(verdict.request_id),
            "head_sha": verdict.head_sha,
            "actor": verdict.actor,
        }
        if verdict.decision is Decision.APPROVED:
            return self._transition(
                self._with(snapshot, status=RunStatus.QUEUED),
                "api",
                EventType.APPROVAL_GRANTED,
                data=data,
            )
        asked = self._transition(
            snapshot, "api", EventType.CHANGES_REQUESTED, data=data
        )
        # A person chose this round, so it spends no repair and gets a full set of
        # automatic ones; the token budget still bounds the total.
        after = self._reimplement(
            self._with(snapshot, status=RunStatus.QUEUED),
            verdict.comment or "changes asked",
            Budget().repairs_remaining,
        )
        return Transition(
            snapshot=after.snapshot, events=(*asked.events, *after.events)
        )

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

    def _record(
        self,
        snapshot: RunSnapshot,
        stage: Stage,
        result: StageResult,
        provider: str,
    ) -> RunSnapshot:
        step = CompletedStep(
            stage=stage,
            attempt=snapshot.attempt,
            summary=result.summary,
            provider=provider,
        )
        budget = snapshot.budget.model_copy(
            update={
                "tokens_remaining": snapshot.budget.tokens_remaining
                - result.usage.total,
                "advisor_tokens_remaining": max(
                    0,
                    snapshot.budget.advisor_tokens_remaining
                    - result.advisor_usage.total,
                ),
            }
        )
        ledger = self._ledger(snapshot, stage, result)
        learned = {
            "branch": result.branch,
            "base_sha": result.base_sha,
            "head_sha": result.head_sha,
            "pull_request": result.pull_request.url if result.pull_request else None,
            "checks": result.checks,
            "findings": result.findings,
            "models": result.models,
        }
        changes: dict[str, Any] = {
            key: value for key, value in learned.items() if value is not None
        }
        if result.skill is not None:
            changes["skill_versions"] = {
                **snapshot.skill_versions,
                stage.value: result.skill,
            }
        if stage is Stage.IMPLEMENTING:
            changes["feedback"] = ""
        if stage is Stage.REVIEWING and result.outcome is StageOutcome.PASSED:
            changes["approval_request"] = self._approval_request(snapshot, result)
        return self._with(
            snapshot,
            completed_steps=(*snapshot.completed_steps, step),
            completed_operations=(*snapshot.completed_operations, *ledger),
            plan=result.plan or snapshot.plan,
            budget=budget,
            in_flight=None,
            **changes,
        )

    @staticmethod
    def _ledger(
        snapshot: RunSnapshot, stage: Stage, result: StageResult
    ) -> tuple[CompletedOperation, ...]:
        """Name the Git objects a finished stage left, so a resume can find them."""
        if snapshot.in_flight is None:
            return ()
        made = {Stage.PLANNING: result.branch, Stage.IMPLEMENTING: result.head_sha}
        kinds = {
            Stage.PLANNING: OperationKind.BRANCH,
            Stage.IMPLEMENTING: OperationKind.COMMIT,
        }
        ref = made.get(stage)
        if ref is None or result.outcome is not StageOutcome.PASSED:
            return ()
        return (
            CompletedOperation(
                operation_id=snapshot.in_flight.operation_id,
                stage=stage,
                kind=kinds[stage],
                ref=ref,
            ),
        )

    @staticmethod
    def _target(snapshot: RunSnapshot) -> str:
        """Name what approving does: keep a branch, or open a draft pull request."""
        issue = snapshot.task.issue
        if issue is None or snapshot.branch is None:
            return snapshot.branch or ""
        return f"{issue.repository}: {snapshot.branch}, as a draft pull request"

    @staticmethod
    def _approval_request(
        snapshot: RunSnapshot, result: StageResult
    ) -> ApprovalRequest:
        if snapshot.head_sha is None or snapshot.branch is None:
            raise InvalidTransitionError("there is no commit to approve")
        checks = json.dumps(
            [check.model_dump(mode="json") for check in snapshot.checks]
        )
        return ApprovalRequest(
            request_id=uuid5(snapshot.run_id, str(len(snapshot.completed_steps))),
            head_sha=snapshot.head_sha,
            target=Workflow._target(snapshot),
            diff=result.diff
            if len(result.diff) <= MAX_DIFF_CHARS
            else result.diff[:MAX_DIFF_CHARS] + TRUNCATED,
            evidence_digest=hashlib.sha256(checks.encode()).hexdigest(),
        )

    @staticmethod
    def _evidence(result: StageResult, provider: str) -> dict[str, JsonValue]:
        return {
            "outcome": result.outcome.value,
            "summary": result.summary,
            "provider": provider,
            "usage": result.usage.model_dump(),
            "advisor_usage": result.advisor_usage.model_dump(),
            "calls": [call.model_dump(mode="json") for call in result.calls],
            "head_sha": result.head_sha,
            "pull_request": result.pull_request.url if result.pull_request else None,
            "checks": [
                check.model_dump(mode="json", exclude={"output"})
                for check in result.checks or ()
            ],
            "findings": [f.model_dump(mode="json") for f in result.findings or ()],
        }

    def _advance(
        self,
        snapshot: RunSnapshot,
        stage: Stage,
        result: StageResult,
        provider: str,
    ) -> Transition:
        remaining = STAGES[STAGES.index(stage) + 1 :]
        if stage is Stage.REVIEWING and snapshot.approval_request is not None:
            waiting = self._with(
                snapshot,
                status=RunStatus.WAITING_FOR_APPROVAL,
                stage=remaining[0],
                attempt=0,
                pending_stages=remaining,
            )
            request = snapshot.approval_request
            return self._transition(
                waiting,
                "worker",
                EventType.APPROVAL_REQUESTED,
                data={
                    "request_id": str(request.request_id),
                    "head_sha": request.head_sha,
                    "target": request.target,
                },
            )
        if remaining:
            advanced = self._with(
                snapshot, stage=remaining[0], attempt=0, pending_stages=remaining
            )
            return Transition(snapshot=advanced, events=())
        # The model that wrote the change; the last stage runs no model.
        author = next(
            (
                step.provider
                for step in reversed(snapshot.completed_steps)
                if step.stage is Stage.IMPLEMENTING
            ),
            provider,
        )
        final = RunResult(
            summary=result.summary,
            provider=author,
            pull_request_url=result.pull_request.url if result.pull_request else None,
        )
        return self._transition(
            self._with(
                snapshot,
                status=RunStatus.COMPLETED,
                stage=None,
                attempt=0,
                pending_stages=(),
                result=final,
            ),
            "worker",
            EventType.RUN_COMPLETED,
            data=final.model_dump(),
        )

    def _repair(self, snapshot: RunSnapshot, feedback: str) -> Transition:
        if not snapshot.budget.repairs_remaining:
            return self._block(snapshot, "repair budget exhausted")
        return self._reimplement(
            snapshot, feedback, snapshot.budget.repairs_remaining - 1
        )

    def _reimplement(
        self, snapshot: RunSnapshot, feedback: str, repairs_remaining: int
    ) -> Transition:
        budget = snapshot.budget.model_copy(
            update={"repairs_remaining": repairs_remaining}
        )
        repairing = self._with(
            snapshot,
            stage=Stage.IMPLEMENTING,
            attempt=0,
            budget=budget,
            feedback=feedback,
            approval_request=None,
            pending_stages=STAGES[STAGES.index(Stage.IMPLEMENTING) :],
        )
        return Transition(snapshot=repairing, events=())

    def _invalidate(self, snapshot: RunSnapshot) -> Transition:
        # The new head has no evidence, so it is checked and approved afresh.
        checking = self._with(
            snapshot,
            stage=Stage.CHECKING,
            attempt=0,
            approval_request=None,
            pending_stages=STAGES[STAGES.index(Stage.CHECKING) :],
        )
        return self._transition(
            checking,
            "worker",
            EventType.APPROVAL_INVALIDATED,
            data={"head_sha": snapshot.head_sha},
        )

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
