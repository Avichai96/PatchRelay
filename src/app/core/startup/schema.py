"""Refuse to start on a database whose schema this code was not written for."""

import logging
from pathlib import Path

from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.client.postgres_client import PostgresClient, PostgresQueryError
from app.core.startup.exceptions import SchemaOutOfDateError

logger = logging.getLogger(__name__)

# src/app/core/startup/schema.py sits four levels below the project root.
MIGRATIONS = Path(__file__).resolve().parents[4] / "migrations"
FIX = "run `uv run local-migrate` (or `alembic upgrade head`) first"


class SchemaGuard:
    """Compares the database's migration revision with the newest one in the code."""

    @staticmethod
    def expected(directory: Path = MIGRATIONS) -> str | None:
        """Return the newest migration this code ships, or None if it ships none."""
        if not directory.is_dir():
            return None
        return ScriptDirectory(str(directory)).get_current_head()

    @staticmethod
    async def require_current(
        client: PostgresClient, directory: Path = MIGRATIONS
    ) -> None:
        """Raise SchemaOutOfDateError unless the database is at the newest revision."""
        expected = SchemaGuard.expected(directory)
        if expected is None:
            logger.warning("No migrations at %s; the schema is not checked", directory)
            return
        try:
            async with client.session() as session:
                query = text("SELECT version_num FROM alembic_version")
                connection = await session.connection()
                found = [row[0] for row in await connection.execute(query)]
        except (PostgresQueryError, SQLAlchemyError) as error:
            raise SchemaOutOfDateError(
                f"the database has no migration history; {FIX}"
            ) from error
        if found != [expected]:
            raise SchemaOutOfDateError(
                f"the database is at {', '.join(found) or 'no revision'} but this "
                f"code expects {expected}; {FIX}"
            )
