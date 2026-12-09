"""Find the ModelProvider adapter that a stage's selection names."""

from collections.abc import Callable, Mapping

from app.modules.execution.domain.provider import ModelProvider, ProviderError
from app.modules.execution.domain.selection import ModelCatalog, ModelSelection


class ProviderUnavailableError(ProviderError):
    """Raised when no adapter is installed or configured for a provider name.

    The message names the provider only, never its settings.
    """


class ProviderRegistry:
    """Builds each adapter on first use.

    A worker without an OpenAI key still runs the stages that name another provider.
    It also holds the catalog and default selection that resolve a stage's model.
    """

    def __init__(
        self,
        factories: Mapping[str, Callable[[], ModelProvider]],
        catalog: ModelCatalog | None = None,
        default: ModelSelection | None = None,
        advisor: ModelSelection | None = None,
    ) -> None:
        self.factories = factories
        self.catalog = catalog or ModelCatalog()
        self.default = default or ModelSelection(provider="fake", model="fake")
        self.advisor = advisor
        self.built: dict[str, ModelProvider] = {}

    def get(self, name: str) -> ModelProvider:
        if name not in self.built:
            factory = self.factories.get(name)
            if factory is None:
                raise ProviderUnavailableError(f"provider {name!r} is not installed")
            try:
                self.built[name] = factory()
            except ValueError as error:
                # Settings validation failed; its text could echo a value.
                raise ProviderUnavailableError(
                    f"provider {name!r} is not configured"
                ) from error
        return self.built[name]
