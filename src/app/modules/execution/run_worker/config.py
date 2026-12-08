"""Settings for the run worker, from RUN_WORKER_* environment variables."""

import os
import socket
from typing import Self
from uuid import uuid4

from pydantic import Field, model_validator

from app.core.settings import EnvSettings


class RunWorkerConfig(EnvSettings):
    """The worker's identity, lease timing and limits."""

    worker_id: str = Field(
        default_factory=lambda: (
            f"{socket.gethostname()}-{os.getpid()}-{uuid4().hex[:6]}"
        ),
        max_length=255,
        validation_alias="RUN_WORKER_ID",
    )
    lease_seconds: float = Field(
        default=30, gt=0, validation_alias="RUN_WORKER_LEASE_SECONDS"
    )
    heartbeat_seconds: float = Field(
        default=10, gt=0, validation_alias="RUN_WORKER_HEARTBEAT_SECONDS"
    )
    poll_seconds: float = Field(
        default=1, gt=0, validation_alias="RUN_WORKER_POLL_SECONDS"
    )
    stage_timeout_seconds: float = Field(
        default=300, gt=0, validation_alias="RUN_WORKER_STAGE_TIMEOUT_SECONDS"
    )

    @model_validator(mode="after")
    def check_heartbeat(self) -> Self:
        # One missed beat must not lose the lease.
        if self.heartbeat_seconds * 2 >= self.lease_seconds:
            raise ValueError(
                "RUN_WORKER_HEARTBEAT_SECONDS must be under half of"
                " RUN_WORKER_LEASE_SECONDS"
            )
        return self
