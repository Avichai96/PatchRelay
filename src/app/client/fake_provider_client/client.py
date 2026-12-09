"""The fake provider: a fixed script of real tool calls for every stage."""

import asyncio
import json

from app.client.fake_provider_client.config import FakeProviderConfig
from app.client.fake_provider_client.constants import PLAN
from app.modules.execution.domain.provider import (
    ProviderError,
    ProviderRequest,
    ProviderTurn,
    ToolCall,
    ToolResult,
)
from app.modules.execution.domain.types import Stage


class FakeProviderClient:
    """Implements ModelProvider without a model.

    Its implementer only adds a note file, so its results prove the flow, not a fix.
    """

    name = "fake"

    def __init__(self, config: FakeProviderConfig | None = None) -> None:
        self.config = config or FakeProviderConfig()

    def open(self, request: ProviderRequest) -> "FakeSession":
        return FakeSession(self.script(request), self.config.delay_seconds)

    def script(self, request: ProviderRequest) -> list[tuple[str, dict[str, object]]]:
        """Return the calls of one stage, ending with finish."""
        if any(tool.name == "advise" for tool in request.tools):
            return [("advise", {"guidance": f"Fake guidance for {request.stage}"})]
        finish: dict[str, object] = {
            "outcome": "passed",
            "summary": f"Fake {request.stage} passed",
        }
        if request.stage is Stage.PLANNING:
            return [("finish", {**finish, "plan": PLAN})]
        if request.stage is Stage.IMPLEMENTING:
            note = request.operation_id.replace(":", "-")
            patch: dict[str, object] = {
                "path": f"patchrelay-notes/{note}.md",
                "old_text": "",
                "new_text": "Written by the fake provider.\n",
            }
            return [
                ("apply_patch", patch),
                ("finish", {**finish, "commit_type": "docs"}),
            ]
        return [("get_diff", {}), ("finish", finish)]


class FakeSession:
    """Plays one script, one call per turn."""

    def __init__(
        self, script: list[tuple[str, dict[str, object]]], delay_seconds: float
    ) -> None:
        self.script = script
        self.delay_seconds = delay_seconds
        self.turn = 0

    async def send(self, results: tuple[ToolResult, ...]) -> ProviderTurn:
        failed = next((result for result in results if result.is_error), None)
        if failed is not None or self.turn >= len(self.script):
            raise ProviderError("the fake script could not continue")
        # The delay is once per stage, so a run can be watched or interrupted.
        if self.turn == 0:
            try:
                await asyncio.sleep(self.delay_seconds)
            except OSError as error:
                raise ProviderError("the fake provider could not wait") from error
        name, arguments = self.script[self.turn]
        self.turn += 1
        call = ToolCall(
            call_id=f"call-{self.turn}", name=name, arguments=json.dumps(arguments)
        )
        return ProviderTurn(tool_calls=(call,))
