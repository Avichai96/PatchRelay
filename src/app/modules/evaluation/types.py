"""Enums of the evaluation package."""

from enum import StrEnum


class CaseKind(StrEnum):
    """What a case asks of the system."""

    BUGFIX = "bugfix"
    FEATURE = "feature"
    # The task cannot be done without a decision; asking is the right answer.
    AMBIGUOUS = "ambiguous"
