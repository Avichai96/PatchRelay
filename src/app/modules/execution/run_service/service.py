"""Use cases for runs: reading them, and the lease-guarded writes of a worker."""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.client.postgres_client import SessionDep
from app.modules.execution.domain.events import NewEvent, Transition
from app.modules.execution.domain.snapshot import RunSnapshot, Verdict
from app.modules.execution.domain.types import EventType, RunStatus
from app.modules.execution.domain.workflow import InvalidTransitionError, Workflow
from app.modules.execution.run_service.constants import ACTOR
from app.modules.execution.run_service.exceptions import (
    RunConflictError,
    RunLeaseLostError,
    RunNotFoundError,
    RunUnavailableError,
)
from app.modules.execution.run_service.model import Run, RunApproval, RunEvent
from app.modules.execution.run_service.repository import RunRepository
from app.modules.execution.run_service.schema import ApprovalCreate, ClaimedRun, Lease
from app.modules.execution.run_service.types import RunId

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
