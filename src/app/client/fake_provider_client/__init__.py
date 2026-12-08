"""A deterministic ModelProvider that calls no model, for M1 and for tests."""

from .client import FakeProviderClient
from .config import FakeProviderConfig

__all__ = ["FakeProviderClient", "FakeProviderConfig"]
