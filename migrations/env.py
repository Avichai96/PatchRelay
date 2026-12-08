"""Alembic environment: migrates the Postgres client's database to the models."""

import asyncio
import logging

from alembic import context
from sqlalchemy.engine import Connection
from sqlmodel import SQLModel

from app import models  # noqa: F401
from app.client.postgres_client import PostgresClient, PostgresConfig

# Alembic is configured in pyproject.toml, so no alembic.ini sets up logging.
logging.basicConfig(format="%(levelname)-5.5s [%(name)s] %(message)s")
logging.getLogger("alembic").setLevel(logging.INFO)

# The models import registers every table, so autogenerate sees the whole schema.
target_metadata = SQLModel.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=PostgresConfig().url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    # The client creates pg_trgm first, which the migrations rely on.
    async with PostgresClient() as postgres:
        await postgres.run_sync(run_migrations)


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
