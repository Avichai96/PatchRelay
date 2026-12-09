"""What executing a stage concluded, whether a model, a check or git did the work."""

from pydantic import Field

from .provider import Usage
from .snapshot import CheckResult, Finding, FrozenModel
from .types import StageOutcome


class StageResult(FrozenModel):
    """The outcome of one stage and what it learned; None leaves a field as it was."""

    outcome: StageOutcome
    summary: str = Field(max_length=4000)
    usage: Usage = Usage()
    plan: tuple[str, ...] = ()
    branch: str | None = None
    base_sha: str | None = None
    head_sha: str | None = None
    checks: tuple[CheckResult, ...] | None = None
    findings: tuple[Finding, ...] | None = None
    feedback: str = ""
    diff: str = ""
    # The Conventional Commits type of the implementer's change.
    commit_type: str = "chore"
