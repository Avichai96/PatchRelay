"""Find the providers this process could use, without calling any of them."""

from collections.abc import Collection
from pathlib import Path

from app.modules.execution.domain.selection import ModelCatalog
from app.modules.execution.provider_service.constants import (
    CREDENTIAL_SOURCES,
    HOME_PREFIX,
    KEYLESS,
)
from app.modules.execution.provider_service.schema import ModelRead, ProviderRead
from app.modules.execution.provider_service.types import ProviderState


class ProviderDiscovery:
    """Checks the environment and the home directory for credential sources.

    It starts no session and opens no file. A source that is present says only that
    the provider may work: Bedrock, for one, can still refuse every call.
    """

    def __init__(
        self, installed: Collection[str], variables: Collection[str], home: Path
    ) -> None:
        self.installed = installed
        # Names of the credential variables that are set.
        self.variables = variables
        self.home = home

    def discover(self, catalog: ModelCatalog) -> list[ProviderRead]:
        names = sorted({*self.installed, *CREDENTIAL_SOURCES})
        return [self._read(name, catalog) for name in names]

    def _read(self, name: str, catalog: ModelCatalog) -> ProviderRead:
        sources = self._sources(name)
        if name not in self.installed:
            state = ProviderState.NO_ADAPTER
        elif sources or name in KEYLESS:
            state = ProviderState.READY
        else:
            state = ProviderState.UNCONFIGURED
        models = [
            ModelRead(model=info.model, efforts=list(info.efforts))
            for info in catalog.models.values()
            if info.provider == name
        ]
        return ProviderRead(name=name, state=state, sources=sources, models=models)

    def _sources(self, name: str) -> list[str]:
        variables, files = CREDENTIAL_SOURCES.get(name, ((), ()))
        found = [variable for variable in variables if variable in self.variables]
        found += [
            f"{HOME_PREFIX}/{file}" for file in files if (self.home / file).exists()
        ]
        return found
