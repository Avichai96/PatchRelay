"""Types for the provider service."""

from enum import StrEnum


class ProviderState(StrEnum):
    """What this process can tell about a provider without calling it."""

    # The adapter is installed and a credential source is present.
    READY = "ready"
    # The adapter is installed but no credential source was found.
    UNCONFIGURED = "unconfigured"
    # No adapter exists yet, whether or not a credential source was found.
    NO_ADAPTER = "no_adapter"
