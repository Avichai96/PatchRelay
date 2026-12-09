"""Async PostgreSQL client that owns the app's engine."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from types import TracebackType
from typing import Self

import asyncpg
from sqlalchemy import Connection, MetaData, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.client.postgres_client.config import PostgresConfig
from app.client.postgres_client.constants import EXTENSIONS
from app.client.postgres_client.exceptions import (
    PostgresConnectionError,
    PostgresQueryError,
)
from app.client.postgres_client.session import PostgresSession

logger = logging.getLogger(__name__)


class PostgresClient:
    """Async client that owns one SQLAlchemy engine over an asyncpg pool.

    The engine opens on first use or on `async with`, and aclose() disposes it.
    """

    def __init__(
        self, config: PostgresConfig | None = None, *, metadata: MetaData | None = None
    ) -> None:
        self.config = config or PostgresConfig()
        # Tables to create when the engine opens; leave it out when Alembic owns them.
        self.metadata = metadata
        self._engine: AsyncEngine | None = None
        self._lock = asyncio.Lock()

    async def __aenter__(self) -> Self:
        await self._connect()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    @asynccontextmanager
    async def session(self) -> AsyncIterator[PostgresSession]:
        """Open a session; a database error its user leaves uncaught leaves as ours."""
        engine = await self._connect()
        try:
            async with PostgresSession(engine, expire_on_commit=False) as session:
                yield session
        except SQLAlchemyError as error:
            raise PostgresQueryError("the PostgreSQL session failed") from error

    async def run_sync(self, function: Callable[[Connection], object]) -> None:
        """Run a blocking function, such as Alembic's migrations, in one transaction."""
        engine = await self._connect()
        try:
            async with engine.begin() as connection:
                await connection.run_sync(function)
        except SQLAlchemyError as error:
            raise PostgresQueryError("the PostgreSQL transaction failed") from error

    async def aclose(self) -> None:
        async with self._lock:
            if self._engine is None:
                return
            try:
                await self._engine.dispose()
            # Closing runs at shutdown, where a failure should not hide the real exit.
            except (OSError, SQLAlchemyError):
                logger.warning(
                    "Could not close the PostgreSQL engine for %s",
                    self.config.host,
                    exc_info=True,
                )
            self._engine = None
            logger.debug("Closed the PostgreSQL engine for %s", self.config.host)

    async def _connect(self) -> AsyncEngine:
        async with self._lock:
            if self._engine is None:
                engine = create_async_engine(
                    self.config.url,
                    pool_size=self.config.pool_size,
                    max_overflow=self.config.max_overflow,
                    pool_pre_ping=True,
                    connect_args={
                        "command_timeout": self.config.command_timeout,
                        # Every connection gets it, so `<%` in fuzzy_search follows it.
                        "server_settings": {
                            # PostgreSQL ends a transaction left open and silent,
                            # releasing its row locks. In milliseconds.
                            "idle_in_transaction_session_timeout": str(
                                int(self.config.idle_transaction_seconds * 1000)
                            ),
                            "pg_trgm.word_similarity_threshold": str(
                                self.config.fuzzy_threshold
                            ),
                        },
                    },
                )
                try:
                    await self._prepare(engine)
                except (OSError, asyncpg.PostgresError) as error:
                    await engine.dispose()
                    address = f"{self.config.host}:{self.config.port}"
                    message = f"cannot connect to PostgreSQL at {address}"
                    raise PostgresConnectionError(message) from error
                except BaseException:
                    await engine.dispose()
                    raise
                self._engine = engine
                logger.info("Connected to PostgreSQL at %s", self.config.host)
            return self._engine

    async def _prepare(self, engine: AsyncEngine) -> None:
        async with engine.begin() as connection:
            for extension in EXTENSIONS:
                await connection.execute(
                    text(f'CREATE EXTENSION IF NOT EXISTS "{extension}"')
                )
            if self.metadata is not None:
                await connection.run_sync(self.metadata.create_all)
