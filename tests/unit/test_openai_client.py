"""The OpenAI adapter against a mock transport; no request leaves the machine."""

import json

import httpx
import pytest

from app.client.openai_client import OpenAIClient, OpenAIClientError, OpenAIConfig
from app.modules.execution.domain.provider import (
    ProviderRequest,
    ToolDefinition,
    ToolResult,
    UsageLimitError,
)
from app.modules.execution.domain.selection import ModelSelection
from app.modules.execution.domain.types import Stage

CONFIG = OpenAIConfig(api_key="test-key")
REQUEST = ProviderRequest(
    operation_id="op",
    stage=Stage.PLANNING,
    selection=ModelSelection(provider="openai", model="test-model"),
    instructions="plan",
    context="the task",
    tools=(ToolDefinition(name="finish", description="d", input_schema={}),),
)
OUTPUT = [
    {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "blob"},
    {"type": "function_call", "call_id": "c1", "name": "finish", "arguments": "{}"},
]


async def test_each_request_resends_the_whole_stage_statelessly() -> None:
    bodies = []

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-key"
        assert request.url.path == "/v1/responses"
        bodies.append(json.loads(request.content))
        usage = {"input_tokens": 7, "output_tokens": 3}
        return httpx.Response(200, json={"output": OUTPUT, "usage": usage})

    client = OpenAIClient(CONFIG, transport=httpx.MockTransport(answer))
    session = client.open(REQUEST)
    turn = await session.send(())
    await session.send((ToolResult(call_id="c1", output="no", is_error=True),))

    assert turn.tool_calls[0].name == "finish"
    assert turn.usage.total == 10
    first, second = bodies
    assert first["store"] is False
    assert first["include"] == ["reasoning.encrypted_content"]
    assert first["model"] == "test-model"
    assert first["input"] == [{"role": "user", "content": "the task"}]
    assert second["input"] == [
        *first["input"],
        *OUTPUT,
        {"type": "function_call_output", "call_id": "c1", "output": "ERROR: no"},
    ]


@pytest.mark.parametrize(
    "code",
    ["credit_balance_exhausted", "insufficient_quota", "billing_hard_limit_reached"],
)
async def test_an_account_out_of_credit_is_a_usage_limit(code: str) -> None:
    body = {"error": {"code": code}}
    transport = httpx.MockTransport(lambda _: httpx.Response(429, json=body))
    with pytest.raises(UsageLimitError):
        await OpenAIClient(CONFIG, transport=transport).open(REQUEST).send(())


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(429, json={"error": {"code": "rate_limit_exceeded"}}),
        httpx.Response(200, json={"output": []}),
        httpx.Response(200, json={"nothing": 1}),
        httpx.Response(502, text="<html>secret page</html>"),
    ],
)
async def test_failures_become_provider_errors_without_content(
    response: httpx.Response,
) -> None:
    transport = httpx.MockTransport(lambda _: response)
    with pytest.raises(OpenAIClientError) as failure:
        await OpenAIClient(CONFIG, transport=transport).open(REQUEST).send(())
    assert "secret" not in str(failure.value)
    assert "test-key" not in str(failure.value)
