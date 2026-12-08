"""Settings for reading runs, from RUN_EVENTS_* environment variables."""

from pydantic import Field

from app.core.settings import EnvSettings


class RunEventsConfig(EnvSettings):
    """How the event stream follows a run."""

    poll_seconds: float = Field(
        default=0.5, gt=0, le=10, validation_alias="RUN_EVENTS_POLL_SECONDS"
    )
