"""Worktrees that a killed worker left behind are removed, and live ones are not."""

import os
import time
from pathlib import Path

from app.modules.execution.run_worker.profiles import ProfileStore
from app.modules.execution.run_worker.registry import ProviderRegistry
from app.modules.execution.run_worker.stages import StageExecutor

HOUR = 3600


def executor(repository) -> StageExecutor:
    return StageExecutor(
        ProviderRegistry({}),
        ProfileStore(repository.profiles),
        repository.worktrees,
    )


async def leave_worktree(subject: StageExecutor, repository, name: str, age: float):
    """Make a worktree as a stage does, then abandon it as a crash would."""
    path: Path = repository.worktrees / "some-run" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    profile = subject.profiles.get("demo")
    await subject.git.add_worktree(profile.path, path, "HEAD")
    old = time.time() - age
    os.utime(path, (old, old))
    return path


async def test_an_old_worktree_is_removed_and_a_recent_one_is_kept(buggy) -> None:
    subject = executor(buggy)
    stale = await leave_worktree(subject, buggy, "stale", 5 * HOUR)
    live = await leave_worktree(subject, buggy, "live", 1)

    removed = await subject.sweep(2 * HOUR)

    assert removed == 1
    assert not stale.exists()
    assert live.exists()
    listed = buggy.git("worktree", "list", "--porcelain")
    assert str(stale) not in listed
    assert str(live.resolve()) in listed or str(live) in listed


async def test_a_run_directory_goes_when_its_last_attempt_does(buggy) -> None:
    subject = executor(buggy)
    stale = await leave_worktree(subject, buggy, "stale", 5 * HOUR)

    await subject.sweep(2 * HOUR)

    assert not stale.parent.exists()


async def test_sweeping_with_nothing_to_remove_is_harmless(buggy) -> None:
    assert await executor(buggy).sweep(HOUR) == 0
