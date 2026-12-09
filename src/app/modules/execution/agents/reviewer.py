"""The reviewer judges the diff and its evidence with a fresh context."""

from pydantic import Field

from app.modules.execution.agents.base import Answer, BaseAgent
from app.modules.execution.domain.provider import Usage
from app.modules.execution.domain.result import StageResult
from app.modules.execution.domain.snapshot import Finding
from app.modules.execution.domain.types import Severity, Stage, StageOutcome


class ReviewAnswer(Answer):
    """The reviewer's findings; an empty list means nothing to change."""

    findings: list[Finding] = Field(default_factory=list, max_length=50)


class ReviewerAgent(BaseAgent[ReviewAnswer]):
    """Reviews with read-only tools.

    A blocking finding sends the run back, whatever outcome the model reports.
    """

    stage = Stage.REVIEWING
    instructions = (
        "You are an independent reviewer. Check the diff against the acceptance"
        " criteria, likely regressions and the repository's conventions. Mark a"
        " finding blocking only if the change must not be approved as it is."
    )
    tool_names = ("read_file", "search_code", "get_diff")
    answer_model = ReviewAnswer

    def to_result(self, answer: ReviewAnswer, usage: Usage) -> StageResult:
        blocking = [f for f in answer.findings if f.severity is Severity.BLOCKING]
        outcome = StageOutcome(answer.outcome)
        if blocking:
            outcome = StageOutcome.CHANGES_NEEDED
        return StageResult(
            outcome=outcome,
            summary=answer.summary,
            findings=tuple(answer.findings),
            feedback="\n".join(
                f"{f.file}:{f.line or '-'}: {f.rationale} {f.action}" for f in blocking
            ),
            usage=usage,
        )
