"""The tool an executor uses to ask its advisor for guidance."""

from typing import Protocol

from pydantic import Field

from app.modules.execution.domain.provider import ProviderError
from app.modules.execution.tools.base import Tool, ToolError, ToolInput


class Counsel(Protocol):
    """Whoever answers questions; the advisor agent implements it."""

    async def consult(self, question: str) -> str:
        """Return guidance, or raise ToolError when none can be given."""
        ...


class AskAdvisorInput(ToolInput):
    """What the executor wants advice on."""

    question: str = Field(min_length=1, max_length=2000)


class AskAdvisor(Tool[AskAdvisorInput]):
    """Forward a question to the advisor, a limited number of times per stage."""

    name = "ask_advisor"
    description = (
        "Ask a stronger advisor model for guidance when you are unsure how to"
        " proceed. It cannot read files or run tools, so include what it needs."
        " The number of questions is limited."
    )
    input_model = AskAdvisorInput

    def __init__(self, counsel: Counsel, limit: int) -> None:
        self.counsel = counsel
        self.remaining = limit

    async def run(self, arguments: AskAdvisorInput) -> str:
        if self.remaining <= 0:
            raise ToolError("the advisor has been asked as often as this stage allows")
        self.remaining -= 1
        try:
            return await self.counsel.consult(arguments.question)
        except ProviderError as error:
            raise ToolError(f"the advisor is unavailable: {error}") from error

    def target(self, arguments: AskAdvisorInput) -> str:
        # The question may quote task text, so the log keeps only that one was asked.
        return "advisor"
