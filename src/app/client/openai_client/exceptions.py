"""Errors raised by the OpenAI adapter."""

from app.modules.execution.domain.provider import ProviderError, UsageLimitError


class OpenAIClientError(ProviderError):
    """Raised when the API cannot be reached or does not give a usable answer.

    The message holds a status or error code only, never request or response text.
    """


class OpenAIUsageLimitError(OpenAIClientError, UsageLimitError):
    """Raised when the account has no quota or credit left."""
