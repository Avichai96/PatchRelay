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


async def no_sleep(seconds: float) -> None:
    return None


class Waits:
    """Records the waits the client asks for, without spending them."""

    def __init__(self) -> None:
        self.seconds: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.seconds.append(seconds)


def flaky(*answers: httpx.Response):
    """Build a transport that gives each answer once, then repeats the last."""
    left = list(answers)
    calls = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return left.pop(0) if len(left) > 1 else left[0]

    return httpx.MockTransport(answer), calls


OK = httpx.Response(200, json={"output": OUTPUT, "usage": {}})
LIMITED = {"error": {"code": "rate_limit_exceeded"}}


async def test_a_rate_limit_is_waited_out_as_the_api_asks() -> None:
    transport, calls = flaky(
        httpx.Response(429, json=LIMITED, headers={"retry-after": "7"}),
        httpx.Response(429, json=LIMITED),
        OK,
    )
    waits = Waits()

    turn = (
        await OpenAIClient(CONFIG, transport=transport, sleep=waits)
        .open(REQUEST)
        .send(())
    )

    assert turn.tool_calls[0].name == "finish"
    # The API's own wait first, then a doubling one from a second.
    assert waits.seconds == [7.0, 2.0]
    assert len(calls) == 3


async def test_a_brief_outage_is_retried() -> None:
    transport, _ = flaky(httpx.Response(503, text="down"), OK)
    waits = Waits()
    await OpenAIClient(CONFIG, transport=transport, sleep=waits).open(REQUEST).send(())
    assert waits.seconds == [1.0]


async def test_it_gives_up_after_the_configured_attempts() -> None:
    transport, calls = flaky(httpx.Response(429, json=LIMITED))
    config = OpenAIConfig(api_key="test-key", max_attempts=3)
    with pytest.raises(OpenAIClientError):
        await (
            OpenAIClient(config, transport=transport, sleep=Waits())
            .open(REQUEST)
            .send(())
        )
    assert len(calls) == 3


async def test_a_wait_longer_than_the_cap_is_left_to_the_stage() -> None:
    transport, calls = flaky(
        httpx.Response(429, json=LIMITED, headers={"retry-after": "600"})
    )
    waits = Waits()
    with pytest.raises(OpenAIClientError):
        await (
            OpenAIClient(CONFIG, transport=transport, sleep=waits)
            .open(REQUEST)
            .send(())
        )
    assert waits.seconds == []
    assert len(calls) == 1


async def test_a_refused_request_is_not_retried() -> None:
    transport, calls = flaky(httpx.Response(400, json={"error": {"code": "bad"}}))
    with pytest.raises(OpenAIClientError):
        await (
            OpenAIClient(CONFIG, transport=transport, sleep=Waits())
            .open(REQUEST)
            .send(())
        )
    assert len(calls) == 1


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
    client = OpenAIClient(CONFIG, transport=transport, sleep=no_sleep)
    with pytest.raises(OpenAIClientError) as failure:
        await client.open(REQUEST).send(())
    assert "secret" not in str(failure.value)
    assert "test-key" not in str(failure.value)
