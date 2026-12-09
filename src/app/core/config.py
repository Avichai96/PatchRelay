"""Application settings, read from environment variables only."""

from pydantic import Field

from app.core.settings import EnvSettings
from app.core.types import Environment


class Settings(EnvSettings):
    """Every setting the app itself reads from its environment."""

    environment: Environment = Field(
        default=Environment.LOCAL, validation_alias="APP_ENV"
    )
    app_name: str = Field(default="PatchRelay", validation_alias="APP_NAME")
    debug: bool = Field(default=False, validation_alias="DEBUG")


settings = Settings()
