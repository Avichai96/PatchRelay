"""Request and response schemas for the task service."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.modules.execution.domain.selection import ModelPlan
from app.modules.execution.domain.types import RunStatus
from app.modules.execution.run_service.types import RunId
from app.modules.execution.task_service.constants import (
    CRITERION_MAX_LENGTH,
    DESCRIPTION_MAX_LENGTH,
    MAX_CRITERIA,
    NO_NUL,
    TITLE_MAX_LENGTH,
)
from app.modules.execution.task_service.types import TaskId

Criterion = Annotated[
    str,
    StringConstraints(min_length=1, max_length=CRITERION_MAX_LENGTH, pattern=NO_NUL),
]


class TaskCreate(BaseModel):
    """Request body that submits a task.

    It holds only client-controlled fields and rejects any other, such as id.
    """

    model_config = ConfigDict(extra="forbid")

    # The name of a repository profile, never a path.
    repository: str = Field(max_length=64, pattern=r"^[a-z0-9][a-z0-9._-]*$")
    title: str = Field(min_length=1, max_length=TITLE_MAX_LENGTH, pattern=NO_NUL)
    description: str = Field(
        default="", max_length=DESCRIPTION_MAX_LENGTH, pattern=NO_NUL
    )
    acceptance_criteria: list[Criterion] = Field(
        default_factory=list, max_length=MAX_CRITERIA
    )
    # Models and effort for this task; it outranks the repository's profile.
    models: ModelPlan | None = None


class IssueImport(BaseModel):
    """Request body that imports a GitHub issue as a task."""

    model_config = ConfigDict(extra="forbid")

    # https://github.com/owner/name/issues/N, and nothing else.
    url: str = Field(min_length=1, max_length=300)
    models: ModelPlan | None = None


class TaskAccepted(BaseModel):
    """Response body for a submitted task and the run queued for it."""

    task_id: TaskId
    run_id: RunId
    status: RunStatus
