"""ORM model for the task service."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from app.modules.execution.task_service.constants import (
    IDEMPOTENCY_KEY_MAX_LENGTH,
    TITLE_MAX_LENGTH,
)


class Task(SQLModel, table=True):
    """A row in the tasks table: what was asked, as it was asked."""

    __tablename__ = "tasks"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    title: str = Field(sa_type=String(TITLE_MAX_LENGTH))
    description: str = Field(sa_type=Text)
    acceptance_criteria: list[str] = Field(sa_type=JSONB)
    source: str = Field(sa_type=String(32))
    # Null for tasks submitted before M2.
    repository: str | None = Field(default=None, sa_type=String(64))
    # The issue a task was imported from, both set or both null.
    issue_repository: str | None = Field(default=None, sa_type=String(201))
    issue_number: int | None = Field(default=None)
    # Set when the client sent an Idempotency-Key: one task per key, and the digest
    # of the request that made it, so a different request under the key is caught.
    idempotency_key: str | None = Field(
        default=None, sa_type=String(IDEMPOTENCY_KEY_MAX_LENGTH), unique=True
    )
    request_digest: str | None = Field(default=None, sa_type=String(64))
    created_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        nullable=False,
        sa_column_kwargs={"server_default": func.now()},
    )
