"""Errors raised by the Anthropic adapter."""

from app.modules.execution.domain.provider import ProviderError, UsageLimitError


class AnthropicClientError(ProviderError):
    """Raised when the API cannot be reached or does not give a usable answer.

    The message holds a status or stop reason only, never request or response text.
    """


class AnthropicUsageLimitError(AnthropicClientError, UsageLimitError):
    """Raised when the account has no credit left."""
