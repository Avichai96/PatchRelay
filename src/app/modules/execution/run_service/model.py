"""ORM models for the run service: runs, their event log and approvals."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from app.modules.execution.run_service.constants import TERMINAL_STATUSES


class Run(SQLModel, table=True):
    """A row in the runs table, which is also the work queue and the lease.

    status and stage copy the snapshot's, so queries need not read the JSON.
    """

    __tablename__ = "runs"
    __table_args__ = (
        Index("ix_runs_status_created_at", "status", "created_at"),
        # One run at a time per issue; a finished run frees it. The database holds
        # the rule, so two requests cannot both pass a check and both insert.
        Index(
            "uq_runs_active_issue",
            "issue_key",
            unique=True,
            postgresql_where=text(
                "issue_key IS NOT NULL AND status NOT IN ("
                + ", ".join(f"'{status}'" for status in TERMINAL_STATUSES)
                + ")"
            ),
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    task_id: UUID = Field(foreign_key="tasks.id", index=True)
    status: str = Field(sa_type=String(32))
    stage: str | None = Field(default=None, sa_type=String(32))
    snapshot: dict[str, Any] = Field(sa_type=JSONB)
    # owner/name#number of the issue this run works on, null for a local task.
    issue_key: str | None = Field(default=None, sa_type=String(220))
    # The seq of the newest event; incremented under the row lock, so it has no gaps.
    last_event_seq: int = 0
    lease_owner: str | None = Field(default=None, sa_type=String(255))
    lease_expires_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True)
    )
    # Grows with every claim, so a former owner's writes no longer match.
    lease_generation: int = 0
    created_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        nullable=False,
        sa_column_kwargs={"server_default": func.now()},
    )
    updated_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        nullable=False,
        sa_column_kwargs={"server_default": func.now()},
    )


class RunApproval(SQLModel, table=True):
    """A row in the approvals table: one decision on one approval request.

    The key makes a repeated request find the decision already taken.
    """

    __tablename__ = "approvals"

    run_id: UUID = Field(foreign_key="runs.id", primary_key=True)
    request_id: UUID = Field(primary_key=True)
    decision: str = Field(sa_type=String(32))
    head_sha: str = Field(sa_type=String(64))
    target: str = Field(sa_type=String(255))
    evidence_digest: str = Field(sa_type=String(64))
    actor: str = Field(sa_type=String(64))
    comment: str = Field(sa_type=Text)
    decided_at: datetime = Field(sa_type=DateTime(timezone=True))


class RunEvent(SQLModel, table=True):
    """A row in the run_events table, never updated once written.

    The primary key (run_id, seq) is the index that SSE replay reads.
    """

    __tablename__ = "run_events"
    # A backstop to the lease checks: a run can only ever complete once.
    __table_args__ = (
        Index(
            "uq_run_events_one_completion",
            "run_id",
            unique=True,
            postgresql_where=text("type = 'run.completed'"),
        ),
    )

    run_id: UUID = Field(foreign_key="runs.id", primary_key=True)
    seq: int = Field(primary_key=True)
    type: str = Field(sa_type=String(64))
    schema_version: int
    component: str = Field(sa_type=String(32))
    stage: str | None = Field(default=None, sa_type=String(32))
    attempt: int = 0
    data: dict[str, Any] = Field(sa_type=JSONB)
    created_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        nullable=False,
        sa_column_kwargs={"server_default": func.clock_timestamp()},
    )
