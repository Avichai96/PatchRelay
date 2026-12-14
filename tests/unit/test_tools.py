"""What a model's tool calls can and cannot reach."""

from pathlib import Path

import pytest

from app.modules.execution.agents import ReviewerAgent
from app.modules.execution.agents.reviewer import ReviewAnswer
from app.modules.execution.agents.skills import SkillCatalog
from app.modules.execution.domain.provider import Usage
from app.modules.execution.domain.selection import ModelSelection
from app.modules.execution.domain.snapshot import Finding
from app.modules.execution.domain.types import Severity, Stage, StageOutcome
from app.modules.execution.tools.base import Toolbox, ToolError
from app.modules.execution.tools.files import ApplyPatch, ReadFile
from app.modules.execution.tools.workspace import Workspace


async def ignore(tool: str, target: str, succeeded: bool) -> None:
    pass


SELECTION = ModelSelection(provider="fake", model="fake")
REVIEWING = SkillCatalog().skill(Stage.REVIEWING)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "repo").mkdir()
    (tmp_path / "secret.txt").write_text("secret")
    (tmp_path / "repo" / "a.py").write_text("x = 1\nx = 1\n")
    (tmp_path / "repo" / "link").symlink_to(tmp_path / "secret.txt")
    (tmp_path / "repo" / "outside").symlink_to(tmp_path)
    return tmp_path / "repo"


@pytest.mark.parametrize(
    "path",
    [
        "../secret.txt",
        "/etc/hosts",
        "link",
        "outside/secret.txt",
        "outside/new.py",
        ".git/config",
        ".GIT/hooks/pre-commit",
        ".",
    ],
)
def test_paths_cannot_leave_the_worktree_or_enter_git(root: Path, path: str) -> None:
    with pytest.raises(ToolError):
        Workspace(root).resolve(path, write=True)


def test_protected_paths_can_be_read_but_not_written(root: Path) -> None:
    workspace = Workspace(root, ("ci/**", "*.lock"))
    for path in ("ci/deploy.yml", "CI/x/y.yml", "uv.lock"):
        workspace.resolve(path)
        with pytest.raises(ToolError):
            workspace.resolve(path, write=True)


async def test_a_patch_must_match_exactly_once(root: Path) -> None:
    box = Toolbox((ApplyPatch(Workspace(root)),), ignore)
    for old in ("x = 1", "y = 2", ""):
        arguments = f'{{"path": "a.py", "old_text": "{old}", "new_text": "z"}}'
        assert (await box.invoke("apply_patch", arguments))[1]
    assert (root / "a.py").read_text() == "x = 1\nx = 1\n"


async def test_a_tool_that_was_not_given_does_not_exist(root: Path) -> None:
    box = Toolbox((ReadFile(Workspace(root)),), ignore)
    output, failed = await box.invoke("apply_patch", "{}")
    assert failed
    assert "no tool" in output
    with pytest.raises(ValueError, match="may not use"):
        ReviewerAgent(
            None,
            SELECTION,
            Toolbox((ApplyPatch(Workspace(root)),), ignore),
            REVIEWING,
        )


def test_a_blocking_finding_overrides_the_reviewers_verdict(root: Path) -> None:
    reviewer = ReviewerAgent(None, SELECTION, Toolbox((), ignore), REVIEWING)
    finding = Finding(severity=Severity.BLOCKING, file="a.py", rationale="wrong")
    answer = ReviewAnswer(outcome="passed", summary="lgtm", findings=[finding])
    result = reviewer.to_result(answer, Usage())
    assert result.outcome is StageOutcome.CHANGES_NEEDED
    assert "wrong" in result.feedback
