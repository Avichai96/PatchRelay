"""A deterministic ModelProvider that calls no model, for M1 and for tests."""

from app.client.fake_provider_client.client import FakeProviderClient
from app.client.fake_provider_client.config import FakeProviderConfig

__all__ = ["FakeProviderClient", "FakeProviderConfig"]
