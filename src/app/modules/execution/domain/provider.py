"""The ModelProvider boundary: product-defined context and tools, in and out.

A provider only chooses tool calls. The application runs them and keeps the state
needed to resume; an adapter's conversation lives only as long as its session.
"""

from typing import Protocol

from pydantic import Field, JsonValue

from app.modules.execution.domain.base import FrozenModel
from app.modules.execution.domain.selection import ModelSelection
from app.modules.execution.domain.types import Stage


class ToolDefinition(FrozenModel):
    """A tool offered to the model, with the JSON Schema of its input."""

    name: str
    description: str
    input_schema: dict[str, JsonValue]


class ToolCall(FrozenModel):
    """The model asking for a tool; arguments are its unvalidated JSON text."""

    call_id: str
    name: str
    arguments: str


class ToolResult(FrozenModel):
    """What a tool call returned, handed back on the next turn."""

    call_id: str
    output: str
    is_error: bool = False


class Usage(FrozenModel):
    """What provider calls consumed."""

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens

    def plus(self, other: "Usage") -> "Usage":
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
        )


class ProviderRequest(FrozenModel):
    """Everything a session starts from, with no earlier conversation.

    operation_id is stable per run, stage and attempt.
    """

    operation_id: str
    stage: Stage
    selection: ModelSelection
    instructions: str
    context: str
    tools: tuple[ToolDefinition, ...]


class ProviderTurn(FrozenModel):
    """One answer of the model: the tools it wants, and what the answer cost."""

    tool_calls: tuple[ToolCall, ...]
    usage: Usage = Usage()


class ProviderError(Exception):
    """Raised by an adapter when a call fails; the stage may be retried.

    Its message is stored in the event log, so it must hold no secrets or content.
    """


class UsageLimitError(ProviderError):
    """Raised when a provider refuses because its quota or credit is used up.

    Another call to the same model cannot succeed, so the stage moves to the next
    model of the plan's failover list instead of retrying.
    """


class ProviderSession(Protocol):
    """One stage's conversation with a model."""

    async def send(self, results: tuple[ToolResult, ...]) -> ProviderTurn:
        """Return the next turn; the first send has no results."""
        ...


class ModelProvider(Protocol):
    """What the worker needs from a model; adapters implement it."""

    @property
    def name(self) -> str: ...

    def open(self, request: ProviderRequest) -> ProviderSession: ...
