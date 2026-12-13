"""Errors raised by the Bedrock adapter."""

from app.modules.execution.domain.provider import ProviderError, UsageLimitError


class BedrockClientError(ProviderError):
    """Raised when Bedrock cannot be reached or does not give a usable answer.

    The message holds an error code or stop reason only, never request or response text.
    """


class BedrockUsageLimitError(BedrockClientError, UsageLimitError):
    """Raised when a service quota of the account is exceeded."""
