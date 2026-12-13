"""Use cases for runs: reading them, and the lease-guarded writes of a worker."""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.client.postgres_client import SessionDep
from app.modules.execution.domain.events import NewEvent, Transition
from app.modules.execution.domain.handoff import (
    HandoffError,
    HandoffInvalidError,
    HandoffPackage,
    HandoffState,
)
from app.modules.execution.domain.snapshot import RunSnapshot, Verdict
from app.modules.execution.domain.types import EventType, RunStatus, Stage
from app.modules.execution.domain.workflow import InvalidTransitionError, Workflow
from app.modules.execution.run_service.constants import ACTOR
from app.modules.execution.run_service.exceptions import (
    RunConflictError,
    RunHandoffError,
    RunLeaseLostError,
    RunNotFoundError,
    RunUnavailableError,
)
from app.modules.execution.run_service.model import Run, RunApproval, RunEvent
from app.modules.execution.run_service.repository import RunRepository
from app.modules.execution.run_service.schema import (
    ApprovalCreate,
    ClaimedRun,
    HandoffCreate,
    Lease,
    UsageRead,
)
from app.modules.execution.run_service.types import RunId
from app.modules.execution.run_service.usage import UsageReport

logger = logging.getLogger(__name__)


class RunService:
    """Use cases for runs.

    Each write method commits once, so a state change and its events land together.
    """

    def __init__(self, session: SessionDep) -> None:
        self.session = session
        self.repository = RunRepository(session)
        self.workflow = Workflow()

    async def get(self, run_id: RunId) -> Run:
        try:
            run = await self.repository.get(run_id)
        except (SQLAlchemyError, OSError) as error:
            raise RunUnavailableError from error
        if run is None:
            raise RunNotFoundError(run_id)
        return run

    async def events_after(self, run_id: RunId, seq: int) -> Sequence[RunEvent]:
        try:
            return await self.repository.events_after(run_id, seq)
        except (SQLAlchemyError, OSError) as error:
            raise RunUnavailableError from error

    async def usage(self, run_id: RunId) -> UsageRead:
        try:
            await self.get(run_id)
            events = await self.repository.events_after(run_id, 0)
        except (SQLAlchemyError, OSError) as error:
            raise RunUnavailableError from error
        return UsageReport().build(events)

    async def decide(self, run_id: RunId, data: ApprovalCreate) -> RunApproval:
        """Record the owner's decision once; a repeat returns the first record."""
        try:
            run = await self.repository.lock(run_id)
            if run is None:
                raise RunNotFoundError(run_id)
            approval = await self.repository.get_approval(run_id, data.request_id)
            if approval is None:
                approval = await self._record(run, data)
                await self.session.commit()
            elif (approval.decision, approval.head_sha) != (
                data.decision,
                data.head_sha,
            ):
                raise RunConflictError("that request already has another decision")
        except (SQLAlchemyError, OSError) as error:
            raise RunUnavailableError from error
        return approval

    async def export_handoff(self, run_id: RunId) -> HandoffPackage:
        """Describe a run for the models that may continue it."""
        run = await self.get(run_id)
        try:
            snapshot = RunSnapshot.model_validate(run.snapshot)
        except ValidationError as error:
            raise RunHandoffError("the run's snapshot cannot be read") from error
        return HandoffPackage.build(snapshot, self._state(run))

    async def hand_off(self, run_id: RunId, data: HandoffCreate) -> Run:
        """Give a queued or blocked run to new models, if nothing moved since export.

        The ownership change is one conditional update on the lease generation and
        the event sequence, so of two imports of one package only one succeeds.
        """
        package = data.package
        try:
            package.verify()
            if package.run_id != run_id:
                raise HandoffInvalidError("the package is for another run")
            run = await self.get(run_id)
            snapshot = RunSnapshot.model_validate(run.snapshot)
            package.check_current(self._state(run), snapshot)
            transition = self.workflow.hand_off(
                snapshot,
                package_hash=package.content_hash,
                models=data.models,
                actor=ACTOR,
            )
        except HandoffError as error:
            if isinstance(error, HandoffInvalidError):
                raise RunHandoffError(str(error)) from error
            raise RunConflictError(str(error)) from error
        except (ValidationError, InvalidTransitionError) as error:
            raise RunConflictError(f"the run cannot be handed off: {error}") from error
        try:
            moved = await self.repository.hand_off(run_id, package.state, transition)
            await self.session.commit()
        except (SQLAlchemyError, OSError) as error:
            raise RunUnavailableError from error
        if not moved:
            raise RunConflictError("the run is owned or changed; export it again")
        await self.session.refresh(run)
        return run

    @staticmethod
    def _state(run: Run) -> HandoffState:
        return HandoffState(
            status=RunStatus(run.status),
            stage=Stage(run.stage) if run.stage else None,
            lease_generation=run.lease_generation,
            last_event_seq=run.last_event_seq,
        )

    async def claim(self, worker_id: str, ttl_seconds: float) -> ClaimedRun | None:
        """Take ownership of one run, or return None when none is waiting."""
        try:
            run = await self.repository.lock_claimable()
            if run is None:
                return None
            claimed = self._claim_transition(run, worker_id)
            if claimed is None:
                await self._discard(run)
            else:
                lease, transition = claimed
                await self.repository.take(lease, transition, ttl_seconds=ttl_seconds)
            await self.session.commit()
        except (SQLAlchemyError, OSError) as error:
            raise RunUnavailableError from error
        if claimed is None:
            return None
        return ClaimedRun(lease=claimed[0], snapshot=claimed[1].snapshot)

    async def renew(self, lease: Lease, ttl_seconds: float) -> None:
        try:
            renewed = await self.repository.renew(lease, ttl_seconds)
            await self.session.commit()
        except (SQLAlchemyError, OSError) as error:
            raise RunUnavailableError from error
        if not renewed:
            raise RunLeaseLostError(lease.run_id)

    async def apply(self, lease: Lease, transition: Transition) -> RunSnapshot:
        """Persist a transition, only while the caller still owns the run."""
        try:
            written = await self.repository.write(lease, transition)
            if written:
                await self.session.commit()
        except (SQLAlchemyError, OSError) as error:
            raise RunUnavailableError from error
        if not written:
            raise RunLeaseLostError(lease.run_id)
        return transition.snapshot

    async def _record(self, run: Run, data: ApprovalCreate) -> RunApproval:
        try:
            transition = self.workflow.decide(
                RunSnapshot.model_validate(run.snapshot),
                Verdict(**data.model_dump(), actor=ACTOR, decided_at=datetime.now(UTC)),
            )
        except InvalidTransitionError as error:
            raise RunConflictError(str(error)) from error
        recorded = transition.snapshot.approvals[-1]
        approval = RunApproval(run_id=run.id, **recorded.model_dump())
        await self.repository.record_decision(run, approval, transition)
        return approval

    def _claim_transition(
        self, run: Run, worker_id: str
    ) -> tuple[Lease, Transition] | None:
        generation = run.lease_generation + 1
        try:
            transition = self.workflow.claim(
                RunSnapshot.model_validate(run.snapshot),
                worker_id=worker_id,
                generation=generation,
            )
        except (ValidationError, InvalidTransitionError):
            logger.exception("Run %s has an unusable snapshot", run.id)
            return None
        lease = Lease(run_id=run.id, worker_id=worker_id, generation=generation)
        return lease, transition

    async def _discard(self, run: Run) -> None:
        # A snapshot this code can't read would be reclaimed forever, so fail the run.
        run.status = RunStatus.FAILED
        run.lease_owner = None
        run.lease_expires_at = None
        run.last_event_seq += 1
        failed = NewEvent(
            type=EventType.RUN_FAILED,
            component="worker",
            data={"reason": "unusable snapshot"},
        )
        await self.repository.append(run.id, (failed,), last_seq=run.last_event_seq)
