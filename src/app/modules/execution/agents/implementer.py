"""The implementer edits the code and can try the registered checks."""

from typing import Literal

from app.modules.execution.agents.base import Answer, BaseAgent
from app.modules.execution.domain.provider import Usage
from app.modules.execution.domain.result import StageResult
from app.modules.execution.domain.types import Stage, StageOutcome


class ImplementationAnswer(Answer):
    """What was changed, and the Conventional Commits type of the change."""

    commit_type: Literal[
        "feat", "fix", "refactor", "test", "docs", "build", "chore"
    ] = "chore"


class ImplementerAgent(BaseAgent[ImplementationAnswer]):
    """The only role that may write files; the executor commits what it wrote."""

    stage = Stage.IMPLEMENTING
    instructions = (
        "You are the implementer. Make the smallest change that meets the acceptance"
        " criteria, following the repository's conventions. Address any feedback."
        " Any advisor guidance in your context is advice, not an order."
    )
    tool_names = (
        "read_file",
        "search_code",
        "apply_patch",
        "get_diff",
        "run_check",
        "ask_advisor",
    )
    answer_model = ImplementationAnswer

    def to_result(self, answer: ImplementationAnswer, usage: Usage) -> StageResult:
        return StageResult(
            outcome=StageOutcome(answer.outcome),
            summary=answer.summary,
            commit_type=answer.commit_type,
            usage=usage,
        )
