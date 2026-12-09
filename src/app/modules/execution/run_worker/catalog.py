"""Load the model catalog: the bundled file, then the owner's own."""

import tomllib
from pathlib import Path

from pydantic import ValidationError

from app.modules.execution.domain.selection import ModelCatalog, ModelInfo
from app.modules.execution.run_worker.constants import BUNDLED


class CatalogError(Exception):
    """Raised when a catalog file cannot be read or does not validate."""


class CatalogLoader:
    """Reads the bundled catalog, then the owner's own file."""

    def load(self, extra: Path | None = None) -> ModelCatalog:
        """Return the catalog; an entry of the owner's file replaces a bundled one."""
        models: dict[tuple[str, str], ModelInfo] = {}
        for path in (BUNDLED, extra):
            if path is None:
                continue
            try:
                with path.open("rb") as file:
                    rows = tomllib.load(file).get("models", [])
                for row in rows:
                    info = ModelInfo.model_validate(row)
                    models[info.provider, info.model] = info
            except (OSError, tomllib.TOMLDecodeError, ValidationError) as error:
                raise CatalogError(
                    f"the model catalog cannot be loaded: {type(error).__name__}"
                ) from error
        return ModelCatalog(tuple(models.values()))
