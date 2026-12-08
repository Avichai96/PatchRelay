"""The ModelProvider boundary: product-defined context in, structured response out."""

from typing import Protocol

from pydantic import Field

from .snapshot import CompletedStep, FrozenModel, TaskSpec
from .types import Stage, StageOutcome


class Usage(FrozenModel):
    """What one provider call consumed."""

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)


class ProviderRequest(FrozenModel):
    """Everything a provider needs for one stage, with no conversation history.

    operation_id is stable per run, stage and attempt.
    """

    operation_id: str
    stage: Stage
    task: TaskSpec
    plan: tuple[str, ...] = ()
    completed_steps: tuple[CompletedStep, ...] = ()


class ProviderResponse(FrozenModel):
    """A provider's structured answer for one stage."""

    outcome: StageOutcome
    summary: str = Field(max_length=4000)
    # Only the planning stage fills it.
    plan: tuple[str, ...] = ()
    usage: Usage = Usage()


class ProviderError(Exception):
    """Raised by an adapter when a call fails; the stage may be retried.

    Its message is stored in the event log, so it must hold no secrets or content.
    """


class ModelProvider(Protocol):
    """What the worker needs from a model; adapters implement it."""

    @property
    def name(self) -> str: ...

    async def complete(self, request: ProviderRequest) -> ProviderResponse: ...
