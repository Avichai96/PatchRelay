"""Errors raised by the run service; routes map each to an HTTP error."""

from app.modules.execution.run_service.types import RunId


class RunError(Exception):
    """Base of the run service's errors, which carry no HTTP status.

    Catch it to handle any of them; a route maps each to one of core/exceptions.
    """


class RunNotFoundError(RunError):
    """Raised when no run has the requested id.

    A route reports it as a 404 with this message.
    """

    def __init__(self, run_id: RunId) -> None:
        super().__init__(f"Run {run_id} not found")


class RunLeaseLostError(RunError):
    """Raised when a write comes from a worker that no longer owns the run.

    Nothing was written, and the worker must stop working on it.
    """

    def __init__(self, run_id: RunId) -> None:
        super().__init__(f"Run {run_id} is no longer leased to this worker")


class RunConflictError(RunError):
    """Raised when a decision does not fit the run's current state.

    A route reports it as a 409 with this message.
    """


class RunHandoffError(RunError):
    """Raised when a handoff package is not whole or not for this code.

    A route reports it as a 422 with this message.
    """


class RunUnavailableError(RunError):
    """Raised when the database fails or cannot be reached.

    A route reports it as a 503, and main.py logs the error it was raised from.
    """

    def __init__(self) -> None:
        super().__init__("Runs are unavailable; try again later")
