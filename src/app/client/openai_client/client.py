"""Speak the Responses API statelessly: every request carries the whole stage so far.

With store=false nothing is kept by the API, so the session resends each output item,
encrypted reasoning included, followed by the results of its tool calls.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from app.client.openai_client.config import OpenAIConfig
from app.client.openai_client.constants import RETRYABLE_STATUSES, USAGE_LIMIT_CODES
from app.client.openai_client.exceptions import (
    OpenAIClientError,
    OpenAIUsageLimitError,
)
from app.modules.execution.domain.provider import (
    ProviderRequest,
    ProviderTurn,
    ToolCall,
    ToolResult,
    Usage,
)


class OpenAIClient:
    """Implements ModelProvider with raw HTTP requests to POST /responses."""

    name = "openai"

    def __init__(
        self,
        config: OpenAIConfig | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.config = config or OpenAIConfig()
        self.transport = transport
        self.sleep = sleep

    def open(self, request: ProviderRequest) -> "OpenAISession":
        return OpenAISession(self, request)

    async def create_response(self, body: dict[str, Any]) -> dict[str, Any]:
        """Post one request, waiting out rate limits and brief outages.

        A wait that the provider asks for, or that doubles from a second, is spent
        here and not by the stage, so a busy minute does not use up its attempts.
        """
        for attempt in range(1, self.config.max_attempts + 1):
            try:
                response, payload = await self._post(body)
            except OSError as error:
                raise OpenAIClientError("the request could not be sent") from error
            if not (response.is_error or payload.get("error")):
                return payload
            code = (payload.get("error") or {}).get("code")
            message = f"the API answered {response.status_code}, code {code}"
            if code in USAGE_LIMIT_CODES:
                raise OpenAIUsageLimitError(message)
            wait = self._wait(response, attempt)
            if (
                response.status_code not in RETRYABLE_STATUSES
                or attempt == self.config.max_attempts
                or wait > self.config.max_wait_seconds
            ):
                raise OpenAIClientError(message)
            await self._pause(wait)
        raise OpenAIClientError("the request was never sent")

    async def _pause(self, seconds: float) -> None:
        try:
            await self.sleep(seconds)
        except OSError as error:
            raise OpenAIClientError("the client could not wait to retry") from error

    async def _post(
        self, body: dict[str, Any]
    ) -> tuple[httpx.Response, dict[str, Any]]:
        key = self.config.api_key.get_secret_value()
        try:
            async with httpx.AsyncClient(
                base_url=self.config.base_url,
                timeout=self.config.timeout_seconds,
                transport=self.transport,
            ) as http:
                response = await http.post(
                    "/responses",
                    json=body,
                    headers={"Authorization": f"Bearer {key}"},
                )
        except httpx.HTTPError as error:
            raise OpenAIClientError(
                f"the request failed: {type(error).__name__}"
            ) from error
        try:
            payload = response.json()
        except ValueError as error:
            if response.is_error:
                # A gateway's error page: the status says all there is to say.
                return response, {}
            raise OpenAIClientError("the response is not JSON") from error
        if not isinstance(payload, dict):
            raise OpenAIClientError("the response is not an object")
        return response, payload

    @staticmethod
    def _wait(response: httpx.Response, attempt: int) -> float:
        """Return the provider's Retry-After, or a doubling wait from one second."""
        hint = response.headers.get("retry-after", "")
        if hint.replace(".", "", 1).isdigit():
            return float(hint)
        return float(2 ** (attempt - 1))


class OpenAISession:
    """One stage's input items, which exist only in this process."""

    def __init__(self, client: OpenAIClient, request: ProviderRequest) -> None:
        self.client = client
        self.request = request
        self.items: list[dict[str, Any]] = [
            {"role": "user", "content": request.context}
        ]

    async def send(self, results: tuple[ToolResult, ...]) -> ProviderTurn:
        self.items += [
            {
                "type": "function_call_output",
                "call_id": result.call_id,
                "output": f"ERROR: {result.output}"
                if result.is_error
                else result.output,
            }
            for result in results
        ]
        try:
            payload = await self.client.create_response(self._body())
            output = payload["output"]
            calls = tuple(
                ToolCall(
                    call_id=item["call_id"],
                    name=item["name"],
                    arguments=item["arguments"],
                )
                for item in output
                if item["type"] == "function_call"
            )
        except (KeyError, TypeError, ValueError) as error:
            raise OpenAIClientError("the response has an unexpected shape") from error
        if not calls:
            reason = (payload.get("incomplete_details") or {}).get("reason")
            raise OpenAIClientError(f"no tool call in the response ({reason})")
        self.items += output
        return ProviderTurn(tool_calls=calls, usage=self._usage(payload))

    def _body(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.request.selection.model,
            "instructions": self.request.instructions,
            "input": self.items,
            "tools": [
                {
                    "type": "function",
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.input_schema,
                    # The application validates every argument itself.
                    "strict": False,
                }
                for tool in self.request.tools
            ],
            "tool_choice": "required",
            "parallel_tool_calls": False,
            "store": False,
            "include": ["reasoning.encrypted_content"],
            "max_output_tokens": self.client.config.max_output_tokens,
        }
        if effort := self.request.selection.effort:
            body["reasoning"] = {"effort": effort.value}
        return body

    @staticmethod
    def _usage(payload: dict[str, Any]) -> Usage:
        # Read leniently: these field names are not yet verified against the API.
        usage = payload.get("usage")
        if not isinstance(usage, dict):
            return Usage()
        return Usage(
            input_tokens=usage.get("input_tokens") or 0,
            output_tokens=usage.get("output_tokens") or 0,
        )
