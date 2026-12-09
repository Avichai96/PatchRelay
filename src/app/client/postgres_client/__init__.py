"""Async PostgreSQL client that owns the app's engine and sessions."""

from app.client.postgres_client.client import PostgresClient
from app.client.postgres_client.config import PostgresConfig
from app.client.postgres_client.dependencies import SessionDep, postgres
from app.client.postgres_client.exceptions import (
    PostgresClientError,
    PostgresConnectionError,
    PostgresQueryError,
)
from app.client.postgres_client.session import PostgresSession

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
