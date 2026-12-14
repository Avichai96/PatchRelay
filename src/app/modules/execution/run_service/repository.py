"""Database access for the run service.

Lease times are compared on the database's clock, so workers need not agree on one.
"""

from collections.abc import Sequence
from datetime import timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, update
from sqlmodel import col, select

from app.client.postgres_client import PostgresSession
from app.modules.execution.domain.constants import EVENT_SCHEMA_VERSION
from app.modules.execution.domain.events import NewEvent, Transition
from app.modules.execution.domain.handoff import HandoffState
from app.modules.execution.domain.types import RunStatus
from app.modules.execution.run_service.constants import (
    EVENT_BATCH_SIZE,
    TERMINAL_STATUSES,
)
from app.modules.execution.run_service.model import Run, RunApproval, RunEvent
from app.modules.execution.run_service.schema import Lease
from app.modules.execution.run_service.types import RunId


class RunRepository:
    """Reads and writes runs and their events.

    Methods flush but never commit; the service owns the transaction.
    """

    def __init__(self, session: PostgresSession) -> None:
        self.session = session

    async def get(self, run_id: RunId) -> Run | None:
        return await self.session.get(Run, run_id)

    async def for_task(self, task_id: UUID) -> Run | None:
        """Return the run a task was queued with; a task has exactly one so far."""
        statement = select(Run).where(col(Run.task_id) == task_id)
        return (await self.session.exec(statement)).first()

    async def add(self, run: Run, transition: Transition) -> None:
        """Insert a new run with its first events."""
        run.last_event_seq = len(transition.events)
        self.session.add(run)
        await self.session.flush()
        await self.append(run.id, transition.events, last_seq=run.last_event_seq)

    async def active_for_issue(self, issue_key: str) -> Run | None:
        """Return the run working on an issue now, if there is one."""
        statement = select(Run).where(
            col(Run.issue_key) == issue_key,
            col(Run.status).notin_(TERMINAL_STATUSES),
        )
        return (await self.session.exec(statement)).first()

    async def lock(self, run_id: RunId) -> Run | None:
        statement = select(Run).where(col(Run.id) == run_id).with_for_update()
        return (await self.session.exec(statement)).first()

    async def get_approval(
        self, run_id: RunId, request_id: RunId
    ) -> RunApproval | None:
        return await self.session.get(RunApproval, (run_id, request_id))

    async def record_decision(
        self, run: Run, approval: RunApproval, transition: Transition
    ) -> None:
        """Write a decision on a run that this transaction has locked."""
        snapshot = transition.snapshot
        run.status = snapshot.status
        run.stage = snapshot.stage
        run.snapshot = snapshot.model_dump(mode="json")
        run.last_event_seq += len(transition.events)
        self.session.add(approval)
        await self.append(run.id, transition.events, last_seq=run.last_event_seq)

    async def lock_claimable(self) -> Run | None:
        """Lock the oldest run that is queued or whose lease has expired."""
        expired = and_(
            col(Run.status) == RunStatus.RUNNING,
            col(Run.lease_expires_at) < func.clock_timestamp(),
        )
        statement = (
            select(Run)
            .where(or_(col(Run.status) == RunStatus.QUEUED, expired))
            .order_by(col(Run.created_at))
            .limit(1)
            # Another worker's locked row is skipped, never waited for or shared.
            .with_for_update(skip_locked=True)
        )
        return (await self.session.exec(statement)).first()

    async def take(
        self, lease: Lease, transition: Transition, *, ttl_seconds: float
    ) -> None:
        """Give the lease on a row that lock_claimable locked in this transaction."""
        snapshot = transition.snapshot
        statement = (
            update(Run)
            .where(col(Run.id) == lease.run_id)
            .values(
                status=snapshot.status,
                stage=snapshot.stage,
                snapshot=snapshot.model_dump(mode="json"),
                last_event_seq=col(Run.last_event_seq) + len(transition.events),
                lease_owner=lease.worker_id,
                lease_generation=lease.generation,
                lease_expires_at=self._expiry(ttl_seconds),
                updated_at=func.clock_timestamp(),
            )
            .returning(col(Run.last_event_seq))
        )
        row = (await self.session.exec(statement)).one()
        await self.append(lease.run_id, transition.events, last_seq=row[0])

    async def hand_off(
        self, run_id: RunId, expected: HandoffState, transition: Transition
    ) -> bool:
        """Reopen a run in one conditional update; False if anything moved first.

        The generation moves up, so a former owner's writes no longer match.
        """
        snapshot = transition.snapshot
        statement = (
            update(Run)
            .where(
                col(Run.id) == run_id,
                col(Run.lease_generation) == expected.lease_generation,
                col(Run.last_event_seq) == expected.last_event_seq,
                col(Run.status) == expected.status,
                or_(
                    col(Run.lease_owner).is_(None),
                    col(Run.lease_expires_at) < func.clock_timestamp(),
                ),
            )
            .values(
                status=snapshot.status,
                stage=snapshot.stage,
                snapshot=snapshot.model_dump(mode="json"),
                last_event_seq=col(Run.last_event_seq) + len(transition.events),
                lease_generation=col(Run.lease_generation) + 1,
                lease_owner=None,
                lease_expires_at=None,
                updated_at=func.clock_timestamp(),
            )
            .returning(col(Run.last_event_seq))
        )
        row = (await self.session.exec(statement)).first()
        if row is None:
            return False
        await self.append(run_id, transition.events, last_seq=row[0])
        return True

    async def renew(self, lease: Lease, ttl_seconds: float) -> bool:
        statement = (
            update(Run)
            .where(*self._owned(lease))
            .values(lease_expires_at=self._expiry(ttl_seconds))
            .returning(col(Run.id))
        )
        return (await self.session.exec(statement)).first() is not None

    async def write(self, lease: Lease, transition: Transition) -> bool:
        """Apply a transition if the lease still holds; return False if it doesn't."""
        snapshot = transition.snapshot
        values: dict[str, object] = {
            "status": snapshot.status,
            "stage": snapshot.stage,
            "snapshot": snapshot.model_dump(mode="json"),
            "last_event_seq": col(Run.last_event_seq) + len(transition.events),
            "updated_at": func.clock_timestamp(),
        }
        # Any status but running means nobody should hold the run any more.
        if snapshot.status is not RunStatus.RUNNING:
            values |= {"lease_owner": None, "lease_expires_at": None}
        statement = (
            update(Run)
            .where(*self._owned(lease))
            .values(**values)
            .returning(col(Run.last_event_seq))
        )
        row = (await self.session.exec(statement)).first()
        if row is None:
            return False
        await self.append(lease.run_id, transition.events, last_seq=row[0])
        return True

    async def append(
        self, run_id: RunId, events: Sequence[NewEvent], *, last_seq: int
    ) -> None:
        """Insert events, the last of them numbered last_seq."""
        first_seq = last_seq - len(events) + 1
        self.session.add_all(
            RunEvent(
                run_id=run_id,
                seq=seq,
                schema_version=EVENT_SCHEMA_VERSION,
                **event.model_dump(mode="json"),
            )
            for seq, event in enumerate(events, start=first_seq)
        )
        await self.session.flush()

    async def events_after(self, run_id: RunId, seq: int) -> Sequence[RunEvent]:
        statement = (
            select(RunEvent)
            .where(col(RunEvent.run_id) == run_id, col(RunEvent.seq) > seq)
            .order_by(col(RunEvent.seq))
            .limit(EVENT_BATCH_SIZE)
        )
        return (await self.session.exec(statement)).all()

    @staticmethod
    def _expiry(ttl_seconds: float) -> ColumnElement[object]:
        return func.clock_timestamp() + timedelta(seconds=ttl_seconds)

    @staticmethod
    def _owned(lease: Lease) -> tuple[ColumnElement[bool], ...]:
        # An expired lease is not ownership, even before another worker takes it.
        return (
            col(Run.id) == lease.run_id,
            col(Run.status) == RunStatus.RUNNING,
            col(Run.lease_owner) == lease.worker_id,
            col(Run.lease_generation) == lease.generation,
            col(Run.lease_expires_at) > func.clock_timestamp(),
        )
