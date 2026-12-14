"""The vocabulary of a webhook delivery."""

from enum import StrEnum


class DeliveryOutcome(StrEnum):
    """What came of a verified delivery; it is stored, so a redelivery repeats it."""

    QUEUED = "queued"
    # Valid, but not a request to work: another event, label, sender or repository.
    IGNORED = "ignored"
    # The issue already has an active run.
    BUSY = "busy"
    # The issue cannot become a task: closed, not found, or not registered.
    REJECTED = "rejected"
