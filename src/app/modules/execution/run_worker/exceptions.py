"""Errors raised by the run worker; the process logs each and keeps polling."""


class RunWorkerError(Exception):
    """Raised when the worker cannot claim or advance a run.

    What failed is chained as __cause__; the lease expires and the run is retried.
    """
