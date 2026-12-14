"""Settings for the run worker, from RUN_WORKER_* environment variables."""

import os
import socket
from pathlib import Path
from typing import Self
from uuid import uuid4

from pydantic import Field, model_validator

from app.core.settings import EnvSettings
from app.modules.execution.domain.selection import ModelSelection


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
    # provider:model[@effort], used where neither the task nor the repository chooses.
    default_model: str = Field(
        default="fake:fake", validation_alias="RUN_WORKER_DEFAULT_MODEL"
    )
    # Optional provider:model[@effort] that advises the executors.
    default_advisor: str | None = Field(
        default=None, validation_alias="RUN_WORKER_DEFAULT_ADVISOR"
    )
    # Extra models for the catalog, in the format of run_worker/models.toml.
    models_file: Path | None = Field(
        default=None, validation_alias="RUN_WORKER_MODELS_FILE"
    )
    # A directory of <stage>.md skill files; the packaged skills when unset.
    skills_dir: Path | None = Field(
        default=None, validation_alias="RUN_WORKER_SKILLS_DIR"
    )
    repositories_file: Path = Field(
        default=Path.home() / ".patchrelay" / "repositories.toml",
        validation_alias="RUN_WORKER_REPOSITORIES_FILE",
    )
    worktree_root: Path = Field(
        default=Path.home() / ".patchrelay" / "worktrees",
        validation_alias="RUN_WORKER_WORKTREE_ROOT",
    )
    # The wait before a stage is tried again doubles with each failed attempt.
    retry_backoff_seconds: float = Field(
        default=2, ge=0, validation_alias="RUN_WORKER_RETRY_BACKOFF_SECONDS"
    )
    retry_backoff_max_seconds: float = Field(
        default=60, ge=0, validation_alias="RUN_WORKER_RETRY_BACKOFF_MAX_SECONDS"
    )
    stage_timeout_seconds: float = Field(
        default=900, gt=0, validation_alias="RUN_WORKER_STAGE_TIMEOUT_SECONDS"
    )

    @model_validator(mode="after")
    def check_default_model(self) -> Self:
        ModelSelection.parse(self.default_model)
        if self.default_advisor:
            ModelSelection.parse(self.default_advisor)
        return self

    @model_validator(mode="after")
    def check_heartbeat(self) -> Self:
        # One missed beat must not lose the lease.
        if self.heartbeat_seconds * 2 >= self.lease_seconds:
            raise ValueError(
                "RUN_WORKER_HEARTBEAT_SECONDS must be under half of"
                " RUN_WORKER_LEASE_SECONDS"
            )
        return self
