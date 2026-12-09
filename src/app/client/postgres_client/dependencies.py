"""The app's shared PostgresClient and the dependency that opens its sessions."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends

from app.client.postgres_client.client import PostgresClient
from app.client.postgres_client.exceptions import PostgresConnectionError
from app.client.postgres_client.session import PostgresSession
from app.core.exceptions import ServiceUnavailableError

# Alembic owns the schema, so run `uv run alembic upgrade head` before starting.
postgres = PostgresClient()


async def get_session() -> AsyncIterator[PostgresSession]:
    try:
        async with postgres.session() as session:
            yield session
    # Without a database no route can answer, so the app says so instead of a 500.
    except PostgresConnectionError as error:
        raise ServiceUnavailableError("The database is unavailable") from error


SessionDep = Annotated[PostgresSession, Depends(get_session)]
