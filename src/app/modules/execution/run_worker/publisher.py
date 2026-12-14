"""Publish an approved commit: push its branch and open a draft pull request.

Both steps are safe to repeat. The branch is read on the remote before it is pushed
to, and the pull request is looked up before it is opened, so a worker that stopped
between them finishes the job without a second pull request.
"""

from pathlib import Path

from app.client.git_client import GitClient
from app.client.github_client import (
    GitHubAuthError,
    GitHubClient,
    GitHubNotFoundError,
    GitHubRejectedError,
)
from app.modules.execution.domain.result import StageResult
from app.modules.execution.domain.snapshot import RunSnapshot
from app.modules.execution.domain.source import PullRequest
from app.modules.execution.domain.types import CheckStatus, StageOutcome

REFUSED = (GitHubAuthError, GitHubNotFoundError, GitHubRejectedError)


class Publisher:
    """Pushes a run's approved head and reports the draft pull request."""

    def __init__(self, git: GitClient, github: GitHubClient) -> None:
        self.git = git
        self.github = github

    async def publish(
        self,
        snapshot: RunSnapshot,
        *,
        repository: Path,
        github: str,
        base: str,
        head_sha: str,
    ) -> StageResult:
        """Publish head_sha; a refusal by GitHub blocks the run, a failure raises."""
        branch = snapshot.branch
        if branch is None:
            return self._blocked("the run has no branch to publish")
        try:
            token = await self.github.token(github)
            url = self.github.remote_url(github)
            remote = await self.git.remote_head(repository, url, branch, token)
            if remote is None:
                await self.git.push(repository, url, head_sha, branch, token)
            elif remote != head_sha:
                return self._blocked(
                    f"branch {branch} exists on {github} at {remote[:12]}, "
                    "not at the approved commit"
                )
            pull = await self.github.find_pull_request(github, branch, base)
            if pull is None:
                pull = await self.github.open_pull_request(
                    github,
                    branch=branch,
                    base=base,
                    title=snapshot.task.title,
                    body=self._body(snapshot, head_sha),
                )
        except REFUSED as error:
            return self._blocked(f"GitHub refused the publication: {error}")
        return self._published(github, branch, head_sha, pull)

    @staticmethod
    def _published(
        github: str, branch: str, head_sha: str, pull: PullRequest
    ) -> StageResult:
        state = "draft pull request" if pull.draft else f"{pull.state} pull request"
        return StageResult(
            outcome=StageOutcome.PASSED,
            summary=(
                f"Published {branch} at {head_sha} to {github}: "
                f"{state} #{pull.number}, {pull.url}"
            ),
            pull_request=pull,
        )

    @staticmethod
    def _body(snapshot: RunSnapshot, head_sha: str) -> str:
        issue = snapshot.task.issue
        lines = [
            f"Closes #{issue.number}" if issue else "",
            "",
            snapshot.task.title,
            "",
        ]
        checks = [c for c in snapshot.checks if c.head_sha == head_sha]
        lines += [
            f"- {check.check_id}: "
            f"{'passed' if check.status is CheckStatus.PASSED else check.status}"
            for check in checks
        ]
        lines += [
            "",
            f"Opened as a draft by PatchRelay run {snapshot.run_id} "
            f"at commit {head_sha}, after the owner's approval.",
        ]
        return "\n".join(lines).strip()

    @staticmethod
    def _blocked(reason: str) -> StageResult:
        return StageResult(outcome=StageOutcome.BLOCKED, summary=reason)
