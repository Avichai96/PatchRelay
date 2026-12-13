"""The Anthropic adapter against a mock transport; no request leaves the machine."""

import json

import httpx2 as httpx
import pytest

from app.client.anthropic_client import (
    AnthropicClient,
    AnthropicClientError,
    AnthropicConfig,
)
from app.modules.execution.domain.provider import (
    ProviderRequest,
    ToolDefinition,
    ToolResult,
    UsageLimitError,
)
from app.modules.execution.domain.selection import ModelSelection
from app.modules.execution.domain.types import Effort, Stage

CONFIG = AnthropicConfig(api_key="test-key", max_retries=0)
REQUEST = ProviderRequest(
    operation_id="op",
    stage=Stage.PLANNING,
    selection=ModelSelection(
        provider="anthropic", model="claude-opus-5-5", effort=Effort.HIGH
    ),
    instructions="plan",
    context="the task",
    tools=(
        ToolDefinition(name="finish", description="d", input_schema={"type": "object"}),
    ),
)
CONTENT = [
    {"type": "thinking", "thinking": "", "signature": "sig-1"},
    {"type": "tool_use", "id": "toolu_1", "name": "finish", "input": {"a": 1}},
]


def message(content=None, stop="tool_use", **usage) -> httpx.Response:
    body = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": CONTENT if content is None else content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 5, **usage},
    }
    return httpx.Response(200, json=body)


def client_for(handler) -> AnthropicClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return AnthropicClient(CONFIG, http_client=http)


async def test_a_request_names_the_tools_the_effort_and_no_forced_tool() -> None:
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        # The SDK chooses the header; the key must be the only credential sent.
        assert "test-key" in request.headers["authorization"]
        assert request.url.path == "/v1/messages"
        seen.append(json.loads(request.content))
        return message()

    turn = await client_for(answer).open(REQUEST).send(())

    (body,) = seen
    assert body["model"] == "claude-opus-5-5"
    assert body["max_tokens"] == 16_000
    assert body["system"] == "plan"
    assert body["messages"] == [{"role": "user", "content": "the task"}]
    assert body["tools"] == [
        {"name": "finish", "description": "d", "input_schema": {"type": "object"}}
    ]
    assert body["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
    assert body["output_config"] == {"effort": "high"}
    assert "thinking" not in body
    assert turn.tool_calls[0].call_id == "toolu_1"
    assert json.loads(turn.tool_calls[0].arguments) == {"a": 1}


async def test_the_next_turn_replays_the_assistant_message_and_all_results() -> None:
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return message()

    session = client_for(answer).open(REQUEST)
    await session.send(())
    results = (
        ToolResult(call_id="toolu_1", output="done"),
        ToolResult(call_id="toolu_2", output="bad", is_error=True),
    )
    await session.send(results)

    first, second = seen
    replay = second["messages"]
    assert [m["role"] for m in replay] == ["user", "assistant", "user"]
    # The thinking block comes back as it was, signature and all.
    assert replay[1]["content"][0]["type"] == "thinking"
    assert replay[1]["content"][0]["signature"] == "sig-1"
    assert replay[2]["content"] == [
        {
            "type": "tool_result",
            "tool_use_id": "toolu_1",
            "content": "done",
            "is_error": False,
        },
        {
            "type": "tool_result",
            "tool_use_id": "toolu_2",
            "content": "bad",
            "is_error": True,
        },
    ]
    assert first["messages"] == replay[:1]


async def test_cached_tokens_count_as_input() -> None:
    answer = message(cache_creation_input_tokens=100, cache_read_input_tokens=1000)
    turn = await client_for(lambda _: answer).open(REQUEST).send(())
    assert (turn.usage.input_tokens, turn.usage.output_tokens) == (1110, 5)


async def test_no_effort_leaves_the_models_default() -> None:
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return message()

    plain = ModelSelection(provider="anthropic", model="claude-opus-5-5")
    await (
        client_for(answer)
        .open(REQUEST.model_copy(update={"selection": plain}))
        .send(())
    )
    assert "output_config" not in seen[0]


@pytest.mark.parametrize(
    "response",
    [
        message(stop="refusal"),
        message(stop="max_tokens"),
        message(content=[{"type": "text", "text": "secret words"}], stop="end_turn"),
        httpx.Response(
            429,
            json={
                "type": "error",
                "error": {"type": "rate_limit_error", "message": "secret"},
            },
        ),
        httpx.Response(500, text="<html>secret page</html>"),
    ],
)
async def test_failures_become_provider_errors_without_content(response) -> None:
    with pytest.raises(AnthropicClientError) as failure:
        await client_for(lambda _: response).open(REQUEST).send(())
    assert "secret" not in str(failure.value)
    assert "test-key" not in str(failure.value)


async def test_an_account_without_credit_is_a_usage_limit() -> None:
    body = {
        "type": "error",
        "error": {
            "type": "invalid_request_error",
            "message": "Your credit balance is too low to access the API",
        },
    }
    with pytest.raises(UsageLimitError):
        await (
            client_for(lambda _: httpx.Response(400, json=body)).open(REQUEST).send(())
        )


async def test_another_bad_request_is_an_ordinary_error() -> None:
    body = {"type": "error", "error": {"type": "invalid_request_error", "message": "x"}}
    with pytest.raises(AnthropicClientError) as failure:
        await (
            client_for(lambda _: httpx.Response(400, json=body)).open(REQUEST).send(())
        )
    assert not isinstance(failure.value, UsageLimitError)
