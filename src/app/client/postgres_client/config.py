"""Settings for the Postgres client, read from POSTGRES_* environment variables."""

from pydantic import Field, SecretStr
from sqlalchemy import URL

from app.client.postgres_client.constants import (
    DEFAULT_COMMAND_TIMEOUT_SECONDS,
    DEFAULT_DATABASE,
    DEFAULT_FUZZY_THRESHOLD,
    DEFAULT_HOST,
    DEFAULT_IDLE_TRANSACTION_SECONDS,
    DEFAULT_MAX_OVERFLOW,
    DEFAULT_POOL_SIZE,
    DEFAULT_PORT,
    DEFAULT_USER,
)
from app.core.settings import EnvSettings


class PostgresConfig(EnvSettings):
    """Connection settings for PostgresClient."""

    host: str = Field(default=DEFAULT_HOST, validation_alias="POSTGRES_HOST")
    port: int = Field(default=DEFAULT_PORT, validation_alias="POSTGRES_PORT")
    user: str = Field(default=DEFAULT_USER, validation_alias="POSTGRES_USER")
    password: SecretStr | None = Field(
        default=None, validation_alias="POSTGRES_PASSWORD"
    )
    database: str = Field(default=DEFAULT_DATABASE, validation_alias="POSTGRES_DB")
    pool_size: int = Field(
        default=DEFAULT_POOL_SIZE, validation_alias="POSTGRES_POOL_SIZE"
    )
    max_overflow: int = Field(
        default=DEFAULT_MAX_OVERFLOW, validation_alias="POSTGRES_MAX_OVERFLOW"
    )
    command_timeout: float = Field(
        default=DEFAULT_COMMAND_TIMEOUT_SECONDS,
        validation_alias="POSTGRES_COMMAND_TIMEOUT",
    )
    idle_transaction_seconds: float = Field(
        default=DEFAULT_IDLE_TRANSACTION_SECONDS,
        gt=0,
        validation_alias="POSTGRES_IDLE_TRANSACTION_SECONDS",
    )
    fuzzy_threshold: float = Field(
        default=DEFAULT_FUZZY_THRESHOLD,
        ge=0,
        le=1,
        validation_alias="POSTGRES_FUZZY_THRESHOLD",
    )

    @property
    def url(self) -> URL:
        return URL.create(
            "postgresql+asyncpg",
            username=self.user,
            password=self.password.get_secret_value() if self.password else None,
            host=self.host,
            port=self.port,
            database=self.database,
        )
