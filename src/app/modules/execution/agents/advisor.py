"""The advisor: a model that answers questions in text and never uses a tool."""

from pydantic import Field, ValidationError

from app.modules.execution.agents.constants import ADVISE, ADVISOR_INSTRUCTIONS
from app.modules.execution.domain.calls import ModelCall
from app.modules.execution.domain.provider import (
    ModelProvider,
    ProviderError,
    ProviderRequest,
    ToolDefinition,
    Usage,
)
from app.modules.execution.domain.selection import ModelSelection
from app.modules.execution.domain.types import CallRole, Stage
from app.modules.execution.tools.base import ToolError, ToolInput


class Guidance(ToolInput):
    """The arguments of advise."""

    guidance: str = Field(min_length=1, max_length=4000)


class Advisor:
    """Answers with one provider turn per question and counts what that cost.

    One instance serves one stage, so its usage is that stage's advisor usage.
    """

    def __init__(
        self,
        provider: ModelProvider,
        selection: ModelSelection,
        *,
        stage: Stage,
        operation_id: str,
        tokens_remaining: int,
    ) -> None:
        self.provider = provider
        self.selection = selection
        self.stage = stage
        self.operation_id = operation_id
        # Set by the stage once it has built its own context.
        self.context = ""
        self.tokens_remaining = tokens_remaining
        self.usage = Usage()
        self.calls: list[ModelCall] = []
        self.asked = 0

    async def consult(self, question: str) -> str:
        if self.usage.total >= self.tokens_remaining:
            raise ToolError("the advisor's token budget is used up")
        self.asked += 1
        request = ProviderRequest(
            # Stable per stage and question, so a retried stage repeats it.
            operation_id=f"{self.operation_id}:advice-{self.asked}",
            stage=self.stage,
            selection=self.selection,
            instructions=ADVISOR_INSTRUCTIONS,
            context=f"{self.context}\n\n## Question\n{question}",
            tools=(
                ToolDefinition(
                    name=ADVISE,
                    description="Give your guidance and end your turn.",
                    input_schema=Guidance.model_json_schema(),
                ),
            ),
        )
        turn = await self.provider.open(request).send(())
        self.usage = self.usage.plus(turn.usage)
        self.calls.append(
            ModelCall(role=CallRole.ADVISOR, selection=self.selection, usage=turn.usage)
        )
        call = next((c for c in turn.tool_calls if c.name == ADVISE), None)
        if call is None:
            raise ProviderError("the advisor gave no guidance")
        try:
            return Guidance.model_validate_json(call.arguments).guidance
        except ValidationError as error:
            raise ProviderError("the advisor's guidance was malformed") from error
