"""Errors raised by the task service; routes map each to an HTTP error."""


class TaskError(Exception):
    """Base of the task service's errors, which carry no HTTP status.

    Catch it to handle any of them; a route maps each to one of core/exceptions.
    """


class TaskKeyReusedError(TaskError):
    """Raised when an Idempotency-Key comes back with a different request."""

    def __init__(self) -> None:
        super().__init__("This Idempotency-Key was used for a different request")


class TaskUnavailableError(TaskError):
    """Raised when the database fails or cannot be reached.

    A route reports it as a 503, and main.py logs the error it was raised from.
    """

    def __init__(self) -> None:
        super().__init__("Tasks are unavailable; try again later")
