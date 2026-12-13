"""Run git for a run: its branch, its disposable worktrees and its commits."""

import asyncio
import logging
from pathlib import Path

from app.client.git_client.constants import NO_COMMIT, SAFE_OPTIONS, TIMEOUT_SECONDS
from app.client.git_client.exceptions import GitClientError

logger = logging.getLogger(__name__)


class GitClient:
    """Async wrapper over the git command line.

    Paths and revisions come from the application, never from a model.
    """

    async def resolve(self, repository: Path, revision: str) -> str:
        try:
            return (
                await self._run(
                    repository, "rev-parse", "--verify", f"{revision}^{{commit}}"
                )
            ).strip()
        except OSError as error:
            raise GitClientError("git rev-parse could not run") from error

    async def is_ancestor(
        self, repository: Path, ancestor: str, descendant: str
    ) -> bool:
        """Whether descendant has ancestor in its history; False if unrelated."""
        try:
            base = await self._run(repository, "merge-base", ancestor, descendant)
        except GitClientError as error:
            logger.warning(
                "No common history for %s and %s: %s", ancestor, descendant, error
            )
            return False
        except OSError as error:
            raise GitClientError("git merge-base could not run") from error
        return base.strip() == ancestor

    async def move_branch(
        self, repository: Path, branch: str, new: str, old: str = NO_COMMIT
    ) -> bool:
        """Point branch at new only if it is still at old; False if it isn't.

        This is the compare-and-swap that stops a stale worker moving the branch.
        """
        try:
            await self._run(repository, "update-ref", f"refs/heads/{branch}", new, old)
        except GitClientError as error:
            logger.warning("Branch %s did not move: %s", branch, error)
            return False
        except OSError as error:
            raise GitClientError("git update-ref could not run") from error
        return True

    async def add_worktree(self, repository: Path, path: Path, revision: str) -> None:
        try:
            await self._run(
                repository, "worktree", "add", "--detach", str(path), revision
            )
        except OSError as error:
            raise GitClientError("git worktree add could not run") from error

    async def remove_worktree(self, repository: Path, path: Path) -> None:
        try:
            await self._run(repository, "worktree", "remove", "--force", str(path))
        except OSError as error:
            raise GitClientError("git worktree remove could not run") from error

    async def prune_worktrees(self, repository: Path) -> None:
        """Forget worktrees whose directory is gone, as after a killed worker."""
        try:
            await self._run(repository, "worktree", "prune")
        except OSError as error:
            raise GitClientError("git worktree prune could not run") from error

    async def commit_all(self, worktree: Path, message: str) -> str | None:
        """Commit every change in the worktree; return None when there is none."""
        try:
            await self._run(worktree, "add", "--all")
            if not await self._run(worktree, "status", "--porcelain"):
                return None
            await self._run(worktree, "commit", "--quiet", "--message", message)
            return (await self._run(worktree, "rev-parse", "HEAD")).strip()
        except OSError as error:
            raise GitClientError("git commit could not run") from error

    async def parent_and_message(
        self, repository: Path, revision: str
    ) -> tuple[str, str]:
        try:
            output = await self._run(
                repository, "log", "-1", "--format=%P%x00%B", revision
            )
        except OSError as error:
            raise GitClientError("git log could not run") from error
        parents, _, message = output.partition("\0")
        return parents.split(" ")[0], message

    async def diff(self, directory: Path, base: str, head: str | None = None) -> str:
        """Diff base against head, or against the worktree's files without one."""
        try:
            if head is None:
                # Intent-to-add makes new files show up in the diff.
                await self._run(directory, "add", "--all", "--intent-to-add")
            revisions = (base,) if head is None else (base, head)
            return await self._run(
                directory, "diff", "--no-ext-diff", "--no-textconv", *revisions
            )
        except OSError as error:
            raise GitClientError("git diff could not run") from error

    async def grep(self, worktree: Path, pattern: str) -> str:
        """Search tracked and new files for a regular expression."""
        try:
            return await self._run(
                worktree,
                "grep",
                "--line-number",
                "-I",
                "--untracked",
                "--extended-regexp",
                "-e",
                pattern,
                # git grep exits 1 when nothing matched.
                allowed=(0, 1),
            )
        except OSError as error:
            raise GitClientError("git grep could not run") from error

    async def _run(
        self, directory: Path, *args: str, allowed: tuple[int, ...] = (0,)
    ) -> str:
        process = await asyncio.create_subprocess_exec(
            "git",
            *SAFE_OPTIONS,
            *args,
            cwd=directory,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                stdout, stderr = await process.communicate()
        except TimeoutError as error:
            raise GitClientError(f"git {args[0]} timed out") from error
        finally:
            if process.returncode is None:
                process.kill()
        if process.returncode not in allowed:
            last = stderr.decode(errors="replace").strip().splitlines()[-1:]
            raise GitClientError(f"git {args[0]} failed: {' '.join(last)}")
        return stdout.decode(errors="replace")
