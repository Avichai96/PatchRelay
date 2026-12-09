"""Errors raised by the OpenAI adapter."""

from app.modules.execution.domain.provider import ProviderError


class OpenAIClientError(ProviderError):
    """Raised when the API cannot be reached or does not give a usable answer.

    The message holds a status or error code only, never request or response text.
    """
