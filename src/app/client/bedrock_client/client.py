"""Speak the Converse API statelessly: every request carries the whole stage so far.

The session resends each message it received, including any reasoning blocks, followed
by the results of the tool calls. Nothing is kept by Bedrock between requests.
"""

import asyncio
import json
from typing import Any, Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.client.bedrock_client.config import BedrockConfig
from app.client.bedrock_client.constants import USAGE_LIMIT_CODES
from app.client.bedrock_client.exceptions import (
    BedrockClientError,
    BedrockUsageLimitError,
)
from app.modules.execution.domain.provider import (
    ProviderRequest,
    ProviderTurn,
    ToolCall,
    ToolResult,
    Usage,
)


class ConverseRuntime(Protocol):
    """The one operation used, so tests can stand in for the AWS client."""

    def converse(self, body: dict[str, Any]) -> dict[str, Any]: ...


class AwsRuntime:
    """Calls Converse through boto3, whose client is synchronous."""

    def __init__(self, config: BedrockConfig) -> None:
        session = boto3.Session(profile_name=config.profile, region_name=config.region)
        if session.get_credentials() is None:
            raise ValueError("no AWS credentials were found")
        self.client = session.client(
            "bedrock-runtime",
            config=Config(
                retries={"max_attempts": config.max_attempts, "mode": "adaptive"},
                read_timeout=config.timeout_seconds,
                connect_timeout=10,
            ),
        )

    def converse(self, body: dict[str, Any]) -> dict[str, Any]:
        return dict(self.client.converse(**body))


class BedrockClient:
    """Implements ModelProvider with the Bedrock Converse API."""

    name = "bedrock"

    def __init__(
        self,
        config: BedrockConfig | None = None,
        *,
        runtime: ConverseRuntime | None = None,
    ) -> None:
        self.config = config or BedrockConfig()
        self.runtime: ConverseRuntime = runtime or AwsRuntime(self.config)

    def open(self, request: ProviderRequest) -> "BedrockSession":
        return BedrockSession(self, request)

    async def converse(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(self.runtime.converse, body)
        except ClientError as error:
            code = error.response.get("Error", {}).get("Code", "unknown")
            if code in USAGE_LIMIT_CODES:
                raise BedrockUsageLimitError(f"Bedrock answered with {code}") from error
            raise BedrockClientError(f"Bedrock answered with {code}") from error
        except BotoCoreError as error:
            raise BedrockClientError(
                f"the request failed: {type(error).__name__}"
            ) from error


class BedrockSession:
    """One stage's messages, which exist only in this process."""

    def __init__(self, client: BedrockClient, request: ProviderRequest) -> None:
        self.client = client
        self.request = request
        self.messages: list[dict[str, Any]] = [
            {"role": "user", "content": [{"text": request.context}]}
        ]

    async def send(self, results: tuple[ToolResult, ...]) -> ProviderTurn:
        if results:
            # One user message answers every tool call of the previous turn.
            self.messages.append(
                {"role": "user", "content": [self._result(r) for r in results]}
            )
        payload = await self.client.converse(self._body())
        try:
            message = payload["output"]["message"]
            reason = payload.get("stopReason")
            calls = tuple(
                ToolCall(
                    call_id=block["toolUse"]["toolUseId"],
                    name=block["toolUse"]["name"],
                    arguments=json.dumps(block["toolUse"]["input"]),
                )
                for block in message["content"]
                if "toolUse" in block
            )
        except (KeyError, TypeError, ValueError) as error:
            raise BedrockClientError("the response has an unexpected shape") from error
        if reason == "max_tokens":
            raise BedrockClientError("the answer hit the output token limit")
        if not calls:
            raise BedrockClientError(f"no tool call in the response ({reason})")
        self.messages.append(message)
        return ProviderTurn(tool_calls=calls, usage=self._usage(payload))

    @staticmethod
    def _result(result: ToolResult) -> dict[str, Any]:
        return {
            "toolResult": {
                "toolUseId": result.call_id,
                "content": [{"text": result.output}],
                "status": "error" if result.is_error else "success",
            }
        }

    def _body(self) -> dict[str, Any]:
        selection = self.request.selection
        body: dict[str, Any] = {
            "modelId": selection.model,
            "messages": self.messages,
            "system": [{"text": self.request.instructions}],
            "inferenceConfig": {"maxTokens": self.client.config.max_output_tokens},
            "toolConfig": {
                "tools": [
                    {
                        "toolSpec": {
                            "name": tool.name,
                            "description": tool.description,
                            "inputSchema": {"json": tool.input_schema},
                        }
                    }
                    for tool in self.request.tools
                ],
                # Every turn must be a tool call, which the application validates.
                "toolChoice": {"any": {}},
            },
        }
        if selection.effort:
            body["additionalModelRequestFields"] = {
                "output_config": {"effort": selection.effort.value}
            }
        return body

    @staticmethod
    def _usage(payload: dict[str, Any]) -> Usage:
        usage = payload.get("usage")
        if not isinstance(usage, dict):
            return Usage()
        # Cached tokens still count against the budget.
        read = usage.get("cacheReadInputTokens") or 0
        written = usage.get("cacheWriteInputTokens") or 0
        return Usage(
            input_tokens=(usage.get("inputTokens") or 0) + read + written,
            output_tokens=usage.get("outputTokens") or 0,
        )
