"""The flow every agent shares: converse with a model until it calls finish."""

from abc import ABC, abstractmethod
from typing import ClassVar, Literal

from pydantic import Field, ValidationError

from app.modules.execution.agents.constants import FINISH, SHARED_INSTRUCTIONS
from app.modules.execution.agents.skills import Skill
from app.modules.execution.domain.calls import ModelCall
from app.modules.execution.domain.provider import (
    ModelProvider,
    ProviderError,
    ProviderRequest,
    ToolDefinition,
    ToolResult,
    Usage,
)
from app.modules.execution.domain.result import StageResult
from app.modules.execution.domain.selection import ModelSelection
from app.modules.execution.domain.snapshot import RunSnapshot
from app.modules.execution.domain.types import CallRole, Stage, StageOutcome
from app.modules.execution.tools.base import Toolbox, ToolInput


class Answer(ToolInput):
    """The arguments of finish; roles add their own fields."""

    outcome: Literal["passed", "blocked"] = Field(
        description="blocked when the task cannot be done as asked; explain why"
    )
    summary: str = Field(max_length=2000)


class BaseAgent[AnswerT: Answer](ABC):
    """One role played by whichever ModelProvider it is given.

    A subclass declares its stage, instructions, tool names and answer; it decides
    no status or next stage, which is the workflow's job.
    """

    stage: ClassVar[Stage]
    tool_names: ClassVar[tuple[str, ...]]
    answer_model: type[AnswerT]
    max_turns: ClassVar[int] = 40

    def __init__(
        self,
        provider: ModelProvider,
        selection: ModelSelection,
        toolbox: Toolbox,
        skill: Skill,
    ) -> None:
        # The box is built from tool_names, so a role cannot gain a tool.
        if not set(toolbox.tools) <= set(self.tool_names):
            raise ValueError(f"{type(self).__name__} was given a tool it may not use")
        self.provider = provider
        self.selection = selection
        self.toolbox = toolbox
        self.skill = skill

    async def run(
        self, snapshot: RunSnapshot, operation_id: str, context: str
    ) -> StageResult:
        request = ProviderRequest(
            operation_id=operation_id,
            stage=self.stage,
            selection=self.selection,
            instructions=f"{self.skill.text}\n\n{SHARED_INSTRUCTIONS}",
            context=context,
            tools=(*self.toolbox.definitions(), self._finish_definition()),
        )
        session = self.provider.open(request)
        usage = Usage()
        calls: list[ModelCall] = []
        results: tuple[ToolResult, ...] = ()
        for _ in range(self.max_turns):
            turn = await session.send(results)
            usage = usage.plus(turn.usage)
            calls.append(
                ModelCall(
                    role=CallRole.EXECUTOR, selection=self.selection, usage=turn.usage
                )
            )
            if usage.total >= snapshot.budget.tokens_remaining:
                return self._stopped("token budget exhausted", usage, calls)
            if not turn.tool_calls:
                raise ProviderError("the model called no tool")
            answered: list[ToolResult] = []
            for call in turn.tool_calls:
                if call.name == FINISH:
                    try:
                        answer = self.answer_model.model_validate_json(call.arguments)
                    except ValidationError as error:
                        output, failed = f"invalid arguments: {error}", True
                    else:
                        return self.to_result(answer, usage).model_copy(
                            update={
                                "provider": self.selection.label(),
                                "skill": self.skill.label(),
                                "calls": tuple(calls),
                            }
                        )
                else:
                    output, failed = await self.toolbox.invoke(
                        call.name, call.arguments
                    )
                answered.append(
                    ToolResult(call_id=call.call_id, output=output, is_error=failed)
                )
            results = tuple(answered)
        return self._stopped("turn limit reached without an answer", usage, calls)

    @abstractmethod
    def to_result(self, answer: AnswerT, usage: Usage) -> StageResult:
        """Turn the role's answer into what the workflow understands."""

    def _finish_definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=FINISH,
            description="Report your result and end your turn.",
            input_schema=self.answer_model.model_json_schema(),
        )

    @staticmethod
    def _stopped(reason: str, usage: Usage, calls: list[ModelCall]) -> StageResult:
        return StageResult(
            outcome=StageOutcome.BLOCKED,
            summary=reason,
            usage=usage,
            calls=tuple(calls),
        )
