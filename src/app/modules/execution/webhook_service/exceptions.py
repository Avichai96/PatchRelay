"""Errors raised by the webhook service; the route maps each to an HTTP error."""


class WebhookError(Exception):
    """Base of the webhook service's errors, which carry no HTTP status."""


class WebhookDisabledError(WebhookError):
    """Raised when no webhook secret is set, so no delivery can be trusted."""

    def __init__(self) -> None:
        super().__init__("Webhooks are not enabled")


class WebhookSignatureError(WebhookError):
    """Raised when a delivery's signature does not match its body."""

    def __init__(self) -> None:
        super().__init__("The signature does not match")


class WebhookPayloadError(WebhookError):
    """Raised when a delivery is too large or lacks the headers GitHub always sends."""
