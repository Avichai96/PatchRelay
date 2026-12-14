"""An eval case: a task, the repository it runs on and how it is judged."""

import tomllib
from pathlib import Path
from typing import Self

from pydantic import Field, ValidationError

from app.modules.evaluation.types import CaseKind
from app.modules.execution.domain.base import FrozenModel


class CaseError(Exception):
    """Raised when a case directory cannot be read or does not validate."""


class EvalCase(FrozenModel):
    """One task with a hidden acceptance test.

    `repo/` holds the files the model sees; `hidden/` holds tests it never sees,
    which decide whether the change is right.
    """

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    kind: CaseKind
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    # Files a run must not change, matched from the repository root.
    protected_paths: tuple[str, ...] = ()
    max_files_changed: int = Field(default=4, ge=1)
    # Whether the change must add or update a test file.
    require_tests: bool = True
    directory: Path

    @classmethod
    def load(cls, directory: Path) -> Self:
        try:
            with (directory / "case.toml").open("rb") as file:
                data = tomllib.load(file)
            case = cls.model_validate({**data, "directory": directory})
        except (OSError, tomllib.TOMLDecodeError, ValidationError) as error:
            raise CaseError(f"the case in {directory} is invalid: {error}") from error
        if not (directory / "repo").is_dir():
            raise CaseError(f"the case in {directory} has no repo/ directory")
        if case.kind is not CaseKind.AMBIGUOUS and not (directory / "hidden").is_dir():
            raise CaseError(f"the case in {directory} has no hidden/ tests")
        return case

    @property
    def expects_change(self) -> bool:
        return self.kind is not CaseKind.AMBIGUOUS


class CaseCatalog:
    """Loads the cases under one directory, in name order."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def load(self, ids: tuple[str, ...] = ()) -> list[EvalCase]:
        """Return every case, or only the named ones; an unknown id is an error."""
        found = [
            EvalCase.load(path)
            for path in sorted(self.directory.iterdir())
            if (path / "case.toml").is_file()
        ]
        known = {case.id for case in found}
        if missing := set(ids) - known:
            raise CaseError(f"unknown cases {sorted(missing)}; known: {sorted(known)}")
        return [case for case in found if not ids or case.id in ids]
