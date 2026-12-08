"""The fake provider: the same request always gets the same response."""

import asyncio

from app.modules.execution.domain.provider import (
    ProviderError,
    ProviderRequest,
    ProviderResponse,
)
from app.modules.execution.domain.types import Stage, StageOutcome

from .config import FakeProviderConfig

PLAN = ("Read the task", "Make the change", "Run the checks", "Review the diff")


class FakeProviderClient:
    """Implements ModelProvider by passing every stage after a delay.

    It reads no repository and changes no file, so its results prove only the flow.
    """

    name = "fake"

    def __init__(self, config: FakeProviderConfig | None = None) -> None:
        self.config = config or FakeProviderConfig()

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        try:
            await asyncio.sleep(self.config.delay_seconds)
        except OSError as error:
            raise ProviderError("the fake provider could not wait") from error
        return ProviderResponse(
            outcome=StageOutcome.PASSED,
            summary=f"Fake {request.stage} passed for: {request.task.title}"[:4000],
            plan=PLAN if request.stage is Stage.PLANNING else (),
        )
