"""A throwaway Git repository for one case, and the profile that registers it."""

import json
import subprocess
from pathlib import Path

from app.modules.evaluation.case import EvalCase
from app.modules.evaluation.constants import CHECK_ARGV, CHECK_IMAGE, CHECK_SECONDS


class EvalRepository:
    """Copies the case's repo/ into a new repository with one commit on main."""

    def __init__(self, case: EvalCase, root: Path) -> None:
        self.path = root / "repo"
        self.worktrees = root / "worktrees"
        self.profiles = root / "repositories.toml"
        self.path.mkdir(parents=True)
        for source in sorted((case.directory / "repo").rglob("*")):
            if source.is_file():
                target = self.path / source.relative_to(case.directory / "repo")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(source.read_bytes())
        for args in (
            ("init", "--quiet", "--initial-branch", "main"),
            ("config", "user.name", "Eval"),
            ("config", "user.email", "eval@example.invalid"),
            ("add", "--all"),
            ("commit", "--quiet", "--message", "chore: start"),
        ):
            self.git(*args)
        protected = json.dumps(list(case.protected_paths))
        self.profiles.write_text(
            f"[repositories.{case.id}]\n"
            f"path = {json.dumps(str(self.path))}\n"
            f"protected_paths = {protected}\n"
            f"[[repositories.{case.id}.checks]]\n"
            'id = "tests"\n'
            f"argv = {json.dumps(list(CHECK_ARGV))}\n"
            f"image = {json.dumps(CHECK_IMAGE)}\n"
            f"timeout_seconds = {CHECK_SECONDS}\n"
        )

    def archive(self, ref: str) -> bytes:
        """Return the tree at ref as a tar archive."""
        return subprocess.run(  # noqa: S603 - fixed arguments and our own repository
            ["git", "archive", "--format=tar", ref],  # noqa: S607 - git from PATH
            cwd=self.path,
            check=True,
            capture_output=True,
        ).stdout

    def git(self, *args: str) -> str:
        return subprocess.run(  # noqa: S603 - arguments come from this package
            ["git", *args],  # noqa: S607 - git from PATH
            cwd=self.path,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
