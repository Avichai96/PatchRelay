"""Load the owner's repository profiles from their TOML file."""

import tomllib
from pathlib import Path

from pydantic import ValidationError

from app.modules.execution.domain.profile import RepositoryProfile


class ProfileError(Exception):
    """Raised when the profile file cannot be read or does not validate."""


class ProfileStore:
    """Reads the file on each lookup, so edits apply without a restart."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def all(self) -> list[RepositoryProfile]:
        """Return every registered profile."""
        try:
            with self.path.open("rb") as file:
                repositories = tomllib.load(file).get("repositories", {})
            return [RepositoryProfile.model_validate(r) for r in repositories.values()]
        except (OSError, tomllib.TOMLDecodeError, ValidationError) as error:
            raise ProfileError(
                f"the repository profiles cannot be loaded: {type(error).__name__}"
            ) from error

    def get(self, name: str) -> RepositoryProfile:
        try:
            with self.path.open("rb") as file:
                repositories = tomllib.load(file).get("repositories", {})
            if name not in repositories:
                raise ProfileError(f"repository {name!r} is not registered")
            return RepositoryProfile.model_validate(repositories[name])
        except (OSError, tomllib.TOMLDecodeError, ValidationError) as error:
            raise ProfileError(
                f"the repository profile cannot be loaded: {type(error).__name__}"
            ) from error

    def name_for_github(self, slug: str) -> str:
        """Return the name of the profile registered for a GitHub repository.

        GitHub treats owner and name without regard to case, so this does too. A
        repository nobody registered is an error, never a default.
        """
        wanted = slug.lower()
        found = [
            name
            for name, profile in self._named()
            if profile.github is not None and profile.github.lower() == wanted
        ]
        if len(found) != 1:
            raise ProfileError(f"GitHub repository {slug!r} is not registered once")
        return found[0]

    def _named(self) -> list[tuple[str, RepositoryProfile]]:
        try:
            with self.path.open("rb") as file:
                repositories = tomllib.load(file).get("repositories", {})
            return [
                (name, RepositoryProfile.model_validate(r))
                for name, r in repositories.items()
            ]
        except (OSError, tomllib.TOMLDecodeError, ValidationError) as error:
            raise ProfileError(
                f"the repository profiles cannot be loaded: {type(error).__name__}"
            ) from error
