"""The API and worker refuse to start on a database that is not current."""

import asyncio
from pathlib import Path

import pytest

from app.client.postgres_client import PostgresClient
from app.core.startup.exceptions import SchemaOutOfDateError
from app.core.startup.schema import SchemaGuard
from tests.integration.conftest import DATABASE, Database


def check() -> None:
    async def run() -> None:
        async with PostgresClient() as client:
            await SchemaGuard.require_current(client)

    asyncio.run(run())


@pytest.fixture(autouse=True)
def test_database(monkeypatch: pytest.MonkeyPatch, database: Database) -> Database:
    monkeypatch.setenv("POSTGRES_DB", DATABASE)
    return database


def test_a_migrated_database_passes() -> None:
    check()


def test_a_stale_revision_is_refused(test_database: Database) -> None:
    asyncio.run(test_database.execute("UPDATE alembic_version SET version_num='old'"))
    try:
        with pytest.raises(SchemaOutOfDateError, match="at old but this code expects"):
            check()
    finally:
        asyncio.run(
            test_database.execute(
                # The revision comes from our own migrations directory.
                f"UPDATE alembic_version SET version_num='{SchemaGuard.expected()}'"  # noqa: S608
            )
        )


def test_a_database_without_history_is_refused(test_database: Database) -> None:
    asyncio.run(test_database.execute("ALTER TABLE alembic_version RENAME TO av"))
    try:
        with pytest.raises(SchemaOutOfDateError, match="no migration history"):
            check()
    finally:
        asyncio.run(test_database.execute("ALTER TABLE av RENAME TO alembic_version"))


def test_no_migrations_directory_skips_the_check(tmp_path: Path) -> None:
    assert SchemaGuard.expected(tmp_path / "missing") is None
