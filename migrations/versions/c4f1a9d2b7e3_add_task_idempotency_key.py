"""add task idempotency key

Revision ID: c4f1a9d2b7e3
Revises: e8e72521768a
Create Date: 2026-12-13 10:02:11.482915
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4f1a9d2b7e3"
down_revision: str | Sequence[str] | None = "e8e72521768a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tasks", sa.Column("idempotency_key", sa.String(length=255), nullable=True)
    )
    op.add_column(
        "tasks", sa.Column("request_digest", sa.String(length=64), nullable=True)
    )
    op.create_unique_constraint(
        "uq_tasks_idempotency_key", "tasks", ["idempotency_key"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_tasks_idempotency_key", "tasks", type_="unique")
    op.drop_column("tasks", "request_digest")
    op.drop_column("tasks", "idempotency_key")
