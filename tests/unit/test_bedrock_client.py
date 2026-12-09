"""The Bedrock adapter against a stand-in for the AWS client."""

import json
from typing import Any

import pytest

from app.client.bedrock_client import BedrockClient, BedrockClientError, BedrockConfig
from app.modules.execution.domain.provider import (
    ProviderRequest,
    ToolDefinition,
    ToolResult,
)
from app.modules.execution.domain.selection import ModelSelection
from app.modules.execution.domain.types import Effort, Stage

TOOL_USE = {
    "toolUse": {"toolUseId": "t1", "name": "finish", "input": {"summary": "ok"}}
}


def request(effort: Effort | None = None) -> ProviderRequest:
    return ProviderRequest(
        operation_id="op",
        stage=Stage.PLANNING,
        selection=ModelSelection(provider="bedrock", model="m", effort=effort),
        instructions="plan",
        context="the task",
        tools=(ToolDefinition(name="finish", description="d", input_schema={}),),
    )


class FakeRuntime:
    """Records each request and answers from a list."""

    def __init__(self, *answers: dict[str, Any]) -> None:
        self.answers = list(answers)
        self.bodies: list[dict[str, Any]] = []

    def converse(self, body: dict[str, Any]) -> dict[str, Any]:
        self.bodies.append(json.loads(json.dumps(body)))
        return self.answers.pop(0)


def answer(*blocks: dict[str, Any], reason: str = "tool_use") -> dict[str, Any]:
    message = {"role": "assistant", "content": list(blocks)}
    usage = {"inputTokens": 7, "outputTokens": 3, "cacheReadInputTokens": 2}
    return {"output": {"message": message}, "stopReason": reason, "usage": usage}


def client(runtime: FakeRuntime) -> BedrockClient:
    return BedrockClient(BedrockConfig(), runtime=runtime)


async def test_each_request_resends_the_whole_stage_and_sets_a_token_limit() -> None:
    runtime = FakeRuntime(
        answer({"reasoningContent": {"reasoningText": {"text": "hm"}}}, TOOL_USE),
        answer(TOOL_USE),
    )
    session = client(runtime).open(request())

    turn = await session.send(())
    assert [c.name for c in turn.tool_calls] == ["finish"]
    assert json.loads(turn.tool_calls[0].arguments) == {"summary": "ok"}
    assert (turn.usage.input_tokens, turn.usage.output_tokens) == (9, 3)
    await session.send((ToolResult(call_id="t1", output="fine"),))

    first, second = runtime.bodies
    assert first["modelId"] == "m"
    assert first["inferenceConfig"]["maxTokens"] == 16_000
    assert first["toolConfig"]["toolChoice"] == {"any": {}}
    assert "additionalModelRequestFields" not in first
    # The second request carries the task, the model's whole answer and the result.
    roles = [m["role"] for m in second["messages"]]
    assert roles == ["user", "assistant", "user"]
    assert "reasoningContent" in second["messages"][1]["content"][0]
    assert second["messages"][2]["content"][0]["toolResult"]["status"] == "success"


async def test_an_effort_is_sent_as_a_model_field() -> None:
    runtime = FakeRuntime(answer(TOOL_USE))
    await client(runtime).open(request(Effort.HIGH)).send(())
    fields = runtime.bodies[0]["additionalModelRequestFields"]
    assert fields == {"output_config": {"effort": "high"}}


@pytest.mark.parametrize(
    "bad",
    [
        answer({"text": "words only"}, reason="end_turn"),
        answer(TOOL_USE, reason="max_tokens"),
        {},
    ],
)
async def test_an_unusable_answer_is_a_provider_error(bad) -> None:
    with pytest.raises(BedrockClientError):
        await client(FakeRuntime(bad)).open(request()).send(())
