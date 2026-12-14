"""ORM model for the webhook service."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, String, func
from sqlmodel import Field, SQLModel

from app.modules.execution.webhook_service.constants import REASON_MAX_LENGTH


class WebhookDelivery(SQLModel, table=True):
    """A row in the webhook_deliveries table: one verified delivery, once.

    The id is GitHub's delivery GUID, so a redelivery meets the same row.
    """

    __tablename__ = "webhook_deliveries"

    id: str = Field(sa_type=String(64), primary_key=True)
    event: str = Field(sa_type=String(64))
    repository: str | None = Field(default=None, sa_type=String(201))
    issue_number: int | None = Field(default=None)
    outcome: str = Field(sa_type=String(16))
    reason: str = Field(default="", sa_type=String(REASON_MAX_LENGTH))
    run_id: UUID | None = Field(default=None, foreign_key="runs.id")
    received_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        nullable=False,
        sa_column_kwargs={"server_default": func.now()},
    )
