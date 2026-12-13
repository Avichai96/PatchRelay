"""Repository profiles: which one a GitHub repository may reach."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.modules.execution.domain.profile import RepositoryProfile
from app.modules.execution.run_worker.profiles import ProfileError, ProfileStore


def _store(tmp_path: Path, text: str) -> ProfileStore:
    path = tmp_path / "repositories.toml"
    path.write_text(text, encoding="utf-8")
    return ProfileStore(path)


TWO = """
[repositories.demo]
path = "/tmp/demo"
github = "Owner/Demo"

[repositories.other]
path = "/tmp/other"
"""


def test_a_github_repository_resolves_to_its_profile_whatever_its_case(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path, TWO)
    assert store.name_for_github("owner/demo") == "demo"
    assert store.name_for_github("OWNER/DEMO") == "demo"


@pytest.mark.parametrize("slug", ["owner/unknown", "someone/demo", ""])
def test_an_unregistered_repository_is_refused(tmp_path: Path, slug: str) -> None:
    with pytest.raises(ProfileError):
        _store(tmp_path, TWO).name_for_github(slug)


def test_two_profiles_for_one_repository_are_refused(tmp_path: Path) -> None:
    text = TWO + '\n[repositories.copy]\npath = "/tmp/c"\ngithub = "owner/demo"\n'
    with pytest.raises(ProfileError):
        _store(tmp_path, text).name_for_github("owner/demo")


@pytest.mark.parametrize("slug", ["no-slash", "a/b/c", "a b/c", "../x/y"])
def test_a_malformed_repository_name_does_not_validate(slug: str) -> None:
    with pytest.raises(ValidationError):
        RepositoryProfile(path=Path("x"), github=slug)
