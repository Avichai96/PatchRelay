"""Speak the Messages API statelessly: every request carries the whole stage so far.

The session keeps each assistant message exactly as the API returned it, thinking
blocks included, because the API reads them back on the next request and a model
that did not write them cannot.
"""

import json
from typing import Any, cast

import anthropic
import httpx2
from anthropic.types import MessageParam, ToolParam

from app.client.anthropic_client.config import AnthropicConfig
from app.client.anthropic_client.constants import (
    CREDIT_PHRASE,
    OUT_OF_TOKENS,
    REFUSAL,
)
from app.client.anthropic_client.exceptions import (
    AnthropicClientError,
    AnthropicUsageLimitError,
)
from app.modules.execution.domain.provider import (
    ProviderRequest,
    ProviderTurn,
    ToolCall,
    ToolResult,
    Usage,
)


class AnthropicClient:
    """Implements ModelProvider with the official Anthropic SDK."""

    name = "anthropic"

    def __init__(
        self,
        config: AnthropicConfig | None = None,
        *,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        self.config = config or AnthropicConfig()
        self.sdk = anthropic.AsyncAnthropic(
            api_key=self.config.api_key.get_secret_value(),
            base_url=self.config.base_url,
            timeout=self.config.timeout_seconds,
            max_retries=self.config.max_retries,
            http_client=http_client,
        )

    def open(self, request: ProviderRequest) -> "AnthropicSession":
        return AnthropicSession(self, request)

    async def create(self, body: dict[str, Any]) -> anthropic.types.Message:
        try:
            message: anthropic.types.Message = await self.sdk.messages.create(**body)
        except anthropic.BadRequestError as error:
            if CREDIT_PHRASE in error.message.lower():
                raise AnthropicUsageLimitError(
                    "the account has no credit left"
                ) from error
            raise AnthropicClientError("the API answered 400") from error
        except anthropic.APIStatusError as error:
            raise AnthropicClientError(
                f"the API answered {error.status_code}"
            ) from error
        except anthropic.APIConnectionError as error:
            raise AnthropicClientError(
                f"the request failed: {type(error).__name__}"
            ) from error
        else:
            return message


class AnthropicSession:
    """One stage's messages, which exist only in this process."""

    def __init__(self, client: AnthropicClient, request: ProviderRequest) -> None:
        self.client = client
        self.request = request
        self.messages: list[dict[str, Any]] = [
            {"role": "user", "content": request.context}
        ]

    async def send(self, results: tuple[ToolResult, ...]) -> ProviderTurn:
        if results:
            # Every result of a turn goes in one message, or the model stops
            # making parallel calls.
            self.messages.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": result.call_id,
                            "content": result.output,
                            "is_error": result.is_error,
                        }
                        for result in results
                    ],
                }
            )
        try:
            response = await self.client.create(self._body())
        except OSError as error:
            raise AnthropicClientError("the request could not be sent") from error
        if response.stop_reason == REFUSAL:
            raise AnthropicClientError("the model declined the request")
        if response.stop_reason == OUT_OF_TOKENS:
            raise AnthropicClientError("the answer hit the output token limit")
        calls = tuple(
            ToolCall(
                call_id=block.id, name=block.name, arguments=json.dumps(block.input)
            )
            for block in response.content
            if block.type == "tool_use"
        )
        if not calls:
            raise AnthropicClientError(
                f"no tool call in the response ({response.stop_reason})"
            )
        self.messages.append({"role": "assistant", "content": response.content})
        return ProviderTurn(tool_calls=calls, usage=self._usage(response))

    def _body(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.request.selection.model,
            "max_tokens": self.client.config.max_output_tokens,
            "system": self.request.instructions,
            "messages": cast("list[MessageParam]", self.messages),
            "tools": cast(
                "list[ToolParam]",
                [
                    {
                        "name": tool.name,
                        "description": tool.description,
                        "input_schema": tool.input_schema,
                    }
                    for tool in self.request.tools
                ],
            ),
            # Newer models refuse a forced tool, so the instructions ask for one.
            "tool_choice": {"type": "auto", "disable_parallel_tool_use": True},
        }
        if effort := self.request.selection.effort:
            body["output_config"] = {"effort": effort.value}
        return body

    @staticmethod
    def _usage(response: anthropic.types.Message) -> Usage:
        usage = response.usage
        cached = (usage.cache_creation_input_tokens or 0) + (
            usage.cache_read_input_tokens or 0
        )
        return Usage(
            input_tokens=usage.input_tokens + cached, output_tokens=usage.output_tokens
        )
