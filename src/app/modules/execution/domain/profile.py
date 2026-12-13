"""A repository the owner registered, with the only commands a run may execute."""

from pathlib import Path

from pydantic import Field

from app.modules.execution.domain.base import FrozenModel
from app.modules.execution.domain.constants import GITHUB_REPOSITORY_PATTERN
from app.modules.execution.domain.selection import ModelPlan


class CheckSpec(FrozenModel):
    """One registered check; the command is fixed here, never chosen at run time."""

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    argv: tuple[str, ...] = Field(min_length=1)
    image: str
    timeout_seconds: float = Field(default=300, gt=0)
    network: bool = False


class RepositoryProfile(FrozenModel):
    """Where a repository is and what the policy for working on it says."""

    path: Path
    base_branch: str = "main"
    # The GitHub repository, owner/name, that issues and webhooks may name. A request
    # reaches this profile only through it, so issue text cannot choose another.
    github: str | None = Field(default=None, pattern=GITHUB_REPOSITORY_PATTERN)
    checks: tuple[CheckSpec, ...] = ()
    # Globs, matched from the repository root, that no run may write.
    protected_paths: tuple[str, ...] = ()
    # Models for this repository's runs; a task's own choice outranks it.
    models: ModelPlan | None = None
