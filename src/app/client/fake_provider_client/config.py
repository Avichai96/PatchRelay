"""Settings for the fake provider, from FAKE_PROVIDER_* environment variables."""

from pydantic import Field

from app.core.settings import EnvSettings


class FakeProviderConfig(EnvSettings):
    """How long the fake takes, so a run can be watched or interrupted."""

    delay_seconds: float = Field(
        default=1, ge=0, validation_alias="FAKE_PROVIDER_DELAY_SECONDS"
    )
