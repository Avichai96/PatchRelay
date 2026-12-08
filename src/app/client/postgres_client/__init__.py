"""Async PostgreSQL client that owns the app's engine and sessions."""

from .client import PostgresClient
from .config import PostgresConfig
from .dependencies import SessionDep, postgres
from .exceptions import (
    PostgresClientError,
    PostgresConnectionError,
    PostgresQueryError,
)
from .session import PostgresSession

__all__ = [
    "PostgresClient",
    "PostgresClientError",
    "PostgresConfig",
    "PostgresConnectionError",
    "PostgresQueryError",
    "PostgresSession",
    "SessionDep",
    "postgres",
]
