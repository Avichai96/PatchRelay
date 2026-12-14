"""Skills load from versioned files and identify the text a run followed."""

from pathlib import Path

import pytest

from app.modules.execution.agents.skills import SKILL_STAGES, SkillCatalog, SkillError
from app.modules.execution.domain.types import Stage


def write(directory: Path, name: str, version: str, text: str) -> None:
    (directory / f"{name}.md").write_text(f"---\nversion: {version}\n---\n{text}\n")


@pytest.fixture
def directory(tmp_path: Path) -> Path:
    for stage in SKILL_STAGES:
        write(tmp_path, stage.value, "1", f"Instructions for {stage.value}.")
    return tmp_path


def test_the_packaged_skills_load() -> None:
    catalog = SkillCatalog()
    assert set(catalog.versions()) == {stage.value for stage in SKILL_STAGES}
    assert "implementer" in catalog.skill(Stage.IMPLEMENTING).text


def test_a_label_changes_with_the_text_but_not_the_version(directory: Path) -> None:
    before = SkillCatalog(directory).skill(Stage.PLANNING)
    write(directory, "planning", "1", "Different instructions.")
    after = SkillCatalog(directory).skill(Stage.PLANNING)
    assert before.version == after.version == 1
    assert before.label() != after.label()


def test_the_same_text_has_the_same_label(directory: Path) -> None:
    assert SkillCatalog(directory).versions() == SkillCatalog(directory).versions()


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("no front matter\n", "front matter"),
        ("---\nversion: 1\nno end\n", "unclosed"),
        ("---\nversion: one\n---\ntext\n", "integer version"),
        ("---\nversion: 1\nmodel: x\n---\ntext\n", "unknown front matter"),
        ("---\nversion: 1\n---\n\n", "no instructions"),
    ],
)
def test_a_malformed_file_stops_loading(
    directory: Path, content: str, message: str
) -> None:
    (directory / "reviewing.md").write_text(content)
    with pytest.raises(SkillError, match=message):
        SkillCatalog(directory)


def test_a_missing_file_stops_loading(directory: Path) -> None:
    (directory / "planning.md").unlink()
    with pytest.raises(SkillError, match="cannot be read"):
        SkillCatalog(directory)
