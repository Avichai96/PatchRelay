"""A run follows the skill files it was given and records which ones.

The model is a script, so this proves the wiring and not any skill's quality.
"""

from pathlib import Path

from app.modules.execution.agents.skills import SKILL_STAGES, SkillCatalog
from app.modules.execution.run_worker.config import RunWorkerConfig
from app.modules.execution.run_worker.profiles import ProfileStore
from app.modules.execution.run_worker.registry import ProviderRegistry
from app.modules.execution.run_worker.stages import StageExecutor
from app.modules.execution.run_worker.worker import RunWorker
from tests.integration.test_code_fix import FIX, ScriptedProvider, load, submit


def worker_with(postgres, repository, provider, skills: SkillCatalog) -> RunWorker:
    executor = StageExecutor(
        ProviderRegistry({"fake": lambda: provider}),
        ProfileStore(repository.profiles),
        repository.worktrees,
        skills=skills,
    )
    return RunWorker(postgres, executor, RunWorkerConfig())


def copy_skills(directory: Path, changed: str | None = None) -> SkillCatalog:
    directory.mkdir()
    for stage in SKILL_STAGES:
        text = f"Follow the {stage.value} rules of this test."
        if stage.value == changed:
            text += " Changed."
        (directory / f"{stage.value}.md").write_text(f"---\nversion: 2\n---\n{text}\n")
    return SkillCatalog(directory)


async def test_a_run_records_the_skills_it_followed(
    postgres, buggy, tmp_path: Path
) -> None:
    skills = copy_skills(tmp_path / "skills")
    run_id = await submit(postgres)
    provider = ScriptedProvider(FIX)

    await worker_with(postgres, buggy, provider, skills).run_once()

    run, _ = await load(postgres, run_id)
    assert run.snapshot["skill_versions"] == skills.versions()
    assert all(label.startswith("2@") for label in skills.versions().values())
    implementing = next(r for r in provider.requests if r.stage.value == "implementing")
    assert implementing.instructions.startswith("Follow the implementing rules")


async def test_changing_one_skill_changes_only_its_label(
    postgres, buggy, tmp_path: Path
) -> None:
    before = copy_skills(tmp_path / "before")
    after = copy_skills(tmp_path / "after", changed="reviewing")
    assert before.versions()["planning"] == after.versions()["planning"]
    assert before.versions()["reviewing"] != after.versions()["reviewing"]

    run_id = await submit(postgres)
    await worker_with(postgres, buggy, ScriptedProvider(FIX), after).run_once()
    run, _ = await load(postgres, run_id)
    assert run.snapshot["skill_versions"]["reviewing"] == after.versions()["reviewing"]
