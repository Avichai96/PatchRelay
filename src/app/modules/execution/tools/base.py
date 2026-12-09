"""The shape of every tool and the box that offers and runs them."""

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, ValidationError

from app.client.docker_client import DockerClientError
from app.client.git_client import GitClientError
from app.modules.execution.domain.provider import ToolDefinition
from app.modules.execution.tools.constants import MAX_OUTPUT_CHARS, TOOL_TIMEOUT_SECONDS

# Told after each call: the tool's name, its target and whether it succeeded.
type ToolListener = Callable[[str, str, bool], Awaitable[None]]


class ToolError(Exception):
    """Raised when a call is refused or fails; the model gets the message back."""


class ToolInput(BaseModel):
    """Base of every tool's arguments, which refuse unknown fields."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Tool[InputT: ToolInput](ABC):
    """One capability offered to a model.

    A subclass declares its name, description and input, and implements run.
    """

    name: ClassVar[str]
    # Instance level, since a tool may describe what this run offers.
    description: str
    input_model: type[InputT]

    @abstractmethod
    async def run(self, arguments: InputT) -> str:
        """Do the work and return the text the model reads."""

    def target(self, arguments: InputT) -> str:
        """Name what the call acts on, for the event log; never file contents."""
        return ""

    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=self.name,
            description=self.description,
            input_schema=self.input_model.model_json_schema(),
        )


class Toolbox:
    """The tools one agent was given; any other name is refused.

    Arguments are validated here, so a tool only sees well-formed input.
    """

    def __init__(self, tools: tuple[Tool[Any], ...], listener: ToolListener) -> None:
        self.tools = {tool.name: tool for tool in tools}
        self.listener = listener

    def definitions(self) -> tuple[ToolDefinition, ...]:
        return tuple(tool.definition() for tool in self.tools.values())

    async def invoke(self, name: str, arguments: str) -> tuple[str, bool]:
        """Run a call and return its output and whether it failed."""
        tool = self.tools.get(name)
        if tool is None:
            return f"there is no tool named {name!r}", True
        try:
            parsed = tool.input_model.model_validate_json(arguments)
        except ValidationError as error:
            return f"invalid arguments: {error}", True
        try:
            async with asyncio.timeout(TOOL_TIMEOUT_SECONDS):
                output, failed = await tool.run(parsed), False
        except (ToolError, GitClientError, DockerClientError) as error:
            output, failed = str(error), True
        except TimeoutError:
            output, failed = "the tool timed out", True
        await self.listener(name, tool.target(parsed), not failed)
        return output[:MAX_OUTPUT_CHARS], failed
