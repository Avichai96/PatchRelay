"""What executing a stage concluded, whether a model, a check or git did the work."""

from pydantic import Field

from app.modules.execution.domain.base import FrozenModel
from app.modules.execution.domain.calls import ModelCall
from app.modules.execution.domain.provider import Usage
from app.modules.execution.domain.selection import ModelPlan
from app.modules.execution.domain.snapshot import CheckResult, Finding
from app.modules.execution.domain.source import PullRequest
from app.modules.execution.domain.types import StageOutcome


class StageResult(FrozenModel):
    """The outcome of one stage and what it learned; None leaves a field as it was."""

    outcome: StageOutcome
    summary: str = Field(max_length=4000)
    usage: Usage = Usage()
    # What the advisor consumed during this stage, not part of usage.
    advisor_usage: Usage = Usage()
    # Every provider turn of the stage, executor and advisor, in order.
    calls: tuple[ModelCall, ...] = ()
    plan: tuple[str, ...] = ()
    branch: str | None = None
    base_sha: str | None = None
    head_sha: str | None = None
    checks: tuple[CheckResult, ...] | None = None
    findings: tuple[Finding, ...] | None = None
    feedback: str = ""
    # The draft pull request delivering opened or found.
    pull_request: PullRequest | None = None
    diff: str = ""
    # The models resolved by planning, and who ran this stage.
    models: ModelPlan | None = None
    provider: str = "local"
    # The label of the skill (`<version>@<digest>`) the executor followed.
    skill: str | None = None
    # The Conventional Commits type of the implementer's change.
    commit_type: str = "chore"
