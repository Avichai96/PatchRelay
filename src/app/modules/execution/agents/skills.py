"""Skills: the versioned instructions each role starts from.

A skill is a Markdown file named after its stage, with a `version` in its front
matter. A run records each skill's version and content digest, so an eval can tell
which instructions produced a result.
"""

import hashlib
from pathlib import Path

from app.modules.execution.domain.base import FrozenModel
from app.modules.execution.domain.types import Stage

SKILLS_DIRECTORY = Path(__file__).parent / "skills"
# The stages whose role is played by a model.
SKILL_STAGES = (Stage.PLANNING, Stage.IMPLEMENTING, Stage.REVIEWING)
FRONT_MATTER_FENCE = "---"
DIGEST_LENGTH = 12


class SkillError(Exception):
    """Raised when a skill file is missing or malformed."""


class Skill(FrozenModel):
    """One role's instructions, with the version and digest that identify them."""

    stage: Stage
    version: int
    text: str
    digest: str

    def label(self) -> str:
        """Return `<version>@<digest>`, which changes whenever the text does."""
        return f"{self.version}@{self.digest}"


class SkillCatalog:
    """Loads the skill of every model stage from one directory, at once.

    Loading everything on creation means a bad file stops the worker at start,
    not in the middle of a run.
    """

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or SKILLS_DIRECTORY
        self._skills = {stage: self._load(stage) for stage in SKILL_STAGES}

    def skill(self, stage: Stage) -> Skill:
        try:
            return self._skills[stage]
        except KeyError:
            raise SkillError(f"{stage.value} has no skill") from None

    def versions(self) -> dict[str, str]:
        """Return the label of every skill, by stage name."""
        return {stage.value: skill.label() for stage, skill in self._skills.items()}

    def _load(self, stage: Stage) -> Skill:
        path = self.directory / f"{stage.value}.md"
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError as error:
            raise SkillError(f"the skill file {path} cannot be read") from error
        version, text = self._split(raw, path)
        digest = hashlib.sha256(text.encode()).hexdigest()[:DIGEST_LENGTH]
        return Skill(stage=stage, version=version, text=text, digest=digest)

    @staticmethod
    def _split(raw: str, path: Path) -> tuple[int, str]:
        lines = raw.splitlines()
        if not lines or lines[0].strip() != FRONT_MATTER_FENCE:
            raise SkillError(f"{path} must start with a front matter block")
        try:
            end = next(
                i
                for i, line in enumerate(lines[1:], start=1)
                if line.strip() == FRONT_MATTER_FENCE
            )
        except StopIteration:
            raise SkillError(f"{path} has an unclosed front matter block") from None
        fields = dict(line.split(":", 1) for line in lines[1:end] if ":" in line)
        unknown = {key.strip() for key in fields} - {"version"}
        if unknown:
            raise SkillError(f"{path} has unknown front matter {sorted(unknown)}")
        try:
            version = int(fields["version"].strip())
        except (KeyError, ValueError):
            raise SkillError(f"{path} needs an integer version") from None
        text = "\n".join(lines[end + 1 :]).strip()
        if not text:
            raise SkillError(f"{path} has no instructions")
        return version, text
