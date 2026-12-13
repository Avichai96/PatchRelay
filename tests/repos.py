"""A small Python repository with a bug, and the profile that registers it."""

import json
import subprocess
from pathlib import Path

BUGGY = "def add(a: int, b: int) -> int:\n    return a - b\n"
TEST = """import unittest

from calc import add


class AddTest(unittest.TestCase):
    def test_add(self) -> None:
        self.assertEqual(add(2, 3), 5)
"""
# Passes against the bug, for tests where no model fixes anything.
PASSING_TEST = """import unittest


class NothingTest(unittest.TestCase):
    def test_nothing(self) -> None:
        pass
"""


class DemoRepository:
    """A git repository in a temporary directory, registered as "demo"."""

    def __init__(self, root: Path, *, test: str = TEST) -> None:
        self.path = root / "demo"
        self.worktrees = root / "worktrees"
        self.profiles = root / "repositories.toml"
        self.path.mkdir()
        (self.path / "calc.py").write_text(BUGGY)
        (self.path / "test_calc.py").write_text(test)
        (self.path / "AGENTS.md").write_text("Keep changes small.\n")
        for args in (
            ("init", "--quiet", "--initial-branch", "main"),
            ("config", "user.name", "Owner"),
            ("config", "user.email", "owner@example.invalid"),
            ("add", "--all"),
            ("commit", "--quiet", "--message", "chore: start"),
        ):
            self.git(*args)
        self.profiles.write_text(
            "[repositories.demo]\n"
            f"path = {json.dumps(str(self.path))}\n"
            'github = "owner/demo"\n'
            'protected_paths = ["test_*.py"]\n'
            "[[repositories.demo.checks]]\n"
            'id = "tests"\n'
            'argv = ["python", "-m", "unittest", "-q"]\n'
            'image = "python:3.13-slim"\n'
            "timeout_seconds = 60\n"
        )

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args],  # noqa: S607 - git from PATH
            cwd=self.path,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
