"""Errors raised by the task service; routes map each to an HTTP error."""

from uuid import UUID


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


class IssueRejectedError(TaskError):
    """Raised when an issue cannot become a task.

    A bad URL, a repository nobody registered, a pull request, a closed issue or one
    GitHub does not show us.
    """


class IssueUnavailableError(TaskError):
    """Raised when GitHub cannot be reached or refuses the integration's token."""


class IssueBusyError(TaskError):
    """Raised when a run is already working on the issue.

    The message names that run, so the caller can follow it instead.
    """

    def __init__(self, run_id: UUID) -> None:
        self.run_id = run_id
        super().__init__(f"Run {run_id} is already working on this issue")
