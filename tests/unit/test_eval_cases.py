"""Every eval case is valid: visible tests pass, hidden ones fail, the solution passes.

This runs unittest on the host, so it needs no Docker and no model.
"""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from app.modules.evaluation.case import CaseCatalog, EvalCase
from app.modules.evaluation.constants import CASES_DIRECTORY

CASES = CaseCatalog(CASES_DIRECTORY).load()
SOLVABLE = [case for case in CASES if case.expects_change]


def unittest(directory: Path) -> bool:
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "-q"],
        cwd=directory,
        capture_output=True,
        check=False,
        timeout=60,
    )
    return result.returncode == 0


def workspace(case: EvalCase, root: Path, *, solved: bool) -> Path:
    shutil.copytree(case.directory / "repo", root)
    if solved:
        shutil.copytree(case.directory / "solution", root, dirs_exist_ok=True)
    return root


def test_there_are_seventeen_cases_of_three_kinds() -> None:
    assert len(CASES) == 17
    assert {case.kind.value for case in CASES} == {"bugfix", "feature", "ambiguous"}


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.id)
def test_the_repository_passes_its_own_visible_tests(
    case: EvalCase, tmp_path: Path
) -> None:
    assert unittest(workspace(case, tmp_path / "w", solved=False))


@pytest.mark.parametrize("case", SOLVABLE, ids=lambda case: case.id)
def test_the_hidden_tests_fail_before_the_change(
    case: EvalCase, tmp_path: Path
) -> None:
    root = workspace(case, tmp_path / "w", solved=False)
    shutil.copytree(case.directory / "hidden", root, dirs_exist_ok=True)
    assert not unittest(root)


@pytest.mark.parametrize("case", SOLVABLE, ids=lambda case: case.id)
def test_the_hidden_tests_pass_with_the_solution(
    case: EvalCase, tmp_path: Path
) -> None:
    root = workspace(case, tmp_path / "w", solved=True)
    shutil.copytree(case.directory / "hidden", root, dirs_exist_ok=True)
    assert unittest(root)
    assert unittest(workspace(case, tmp_path / "v", solved=True))
