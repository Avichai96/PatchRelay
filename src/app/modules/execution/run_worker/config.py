"""Settings for the run worker, from RUN_WORKER_* environment variables."""

import os
import socket
from enum import StrEnum
from pathlib import Path
from typing import Self
from uuid import uuid4

from pydantic import Field, model_validator

from app.core.settings import EnvSettings


class ProviderName(StrEnum):
    """The ModelProvider adapters a worker can start with."""

    FAKE = "fake"
    OPENAI = "openai"


class RunWorkerConfig(EnvSettings):
    """The worker's identity, lease timing, limits, provider and workspace."""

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
    provider: ProviderName = Field(
        default=ProviderName.FAKE, validation_alias="RUN_WORKER_PROVIDER"
    )
    repositories_file: Path = Field(
        default=Path.home() / ".patchrelay" / "repositories.toml",
        validation_alias="RUN_WORKER_REPOSITORIES_FILE",
    )
    worktree_root: Path = Field(
        default=Path.home() / ".patchrelay" / "worktrees",
        validation_alias="RUN_WORKER_WORKTREE_ROOT",
    )
    stage_timeout_seconds: float = Field(
        default=900, gt=0, validation_alias="RUN_WORKER_STAGE_TIMEOUT_SECONDS"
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
