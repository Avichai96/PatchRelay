"""Fixed values of this package."""

from collections.abc import Callable, Mapping
from pathlib import Path
from types import MappingProxyType

from app.client.anthropic_client import AnthropicClient
from app.client.bedrock_client import BedrockClient
from app.client.fake_provider_client import FakeProviderClient
from app.client.openai_client import OpenAIClient
from app.modules.execution.domain.provider import ModelProvider

BUNDLED = Path(__file__).with_name("models.toml")

# Far more steps than the repair budget allows, so only a bug reaches it.
RECURSION_LIMIT = 200

STEP_TRAILER = "PatchRelay-Step"

MAX_CONTEXT_DIFF_CHARS = 100_000

# The adapters a worker can build, by the provider name a selection uses.
PROVIDER_FACTORIES: Mapping[str, Callable[[], ModelProvider]] = MappingProxyType(
    {
        "fake": FakeProviderClient,
        "openai": OpenAIClient,
        "bedrock": BedrockClient,
        "anthropic": AnthropicClient,
    }
)
