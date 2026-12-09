"""The planner reads the repository and says how the task will be done."""

from pydantic import Field

from app.modules.execution.agents.base import Answer, BaseAgent
from app.modules.execution.domain.provider import Usage
from app.modules.execution.domain.result import StageResult
from app.modules.execution.domain.types import Stage, StageOutcome


class PlanAnswer(Answer):
    """A short, ordered plan."""

    plan: list[str] = Field(default_factory=list, max_length=20)


class PlannerAgent(BaseAgent[PlanAnswer]):
    """Plans the change without touching any file."""

    stage = Stage.PLANNING
    instructions = (
        "You are the planner. Read the repository's rules and the code involved, then"
        " give a short plan for a focused change that meets the acceptance criteria."
    )
    tool_names = ("read_file", "search_code", "ask_advisor")
    answer_model = PlanAnswer

    def to_result(self, answer: PlanAnswer, usage: Usage) -> StageResult:
        return StageResult(
            outcome=StageOutcome(answer.outcome),
            summary=answer.summary,
            plan=tuple(answer.plan),
            usage=usage,
        )
