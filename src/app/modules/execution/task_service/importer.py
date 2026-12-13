"""Turns a GitHub issue URL into the task it asks for."""

import asyncio
from typing import Self

from app.client.github_client import (
    GitHubAuthError,
    GitHubClient,
    GitHubClientError,
    GitHubNotFoundError,
)
from app.modules.execution.domain.source import Issue, IssueRef, SourceError
from app.modules.execution.run_worker.config import RunWorkerConfig
from app.modules.execution.run_worker.profiles import ProfileError, ProfileStore
from app.modules.execution.task_service.constants import (
    DESCRIPTION_MAX_LENGTH,
    TITLE_MAX_LENGTH,
)
from app.modules.execution.task_service.exceptions import (
    IssueRejectedError,
    IssueUnavailableError,
)
from app.modules.execution.task_service.schema import TaskCreate


class IssueImporter:
    """Reads an issue of a registered repository and shapes it as a task.

    The repository comes from the profile file, matched on the issue's own owner and
    name; nothing in the issue's text can pick another one.
    """

    def __init__(self, github: GitHubClient, profiles: ProfileStore) -> None:
        self.github = github
        self.profiles = profiles

    @classmethod
    def create(cls) -> Self:
        """Build the importer from settings; FastAPI calls it once per request."""
        return cls(GitHubClient(), ProfileStore(RunWorkerConfig().repositories_file))

    async def fetch(self, url: str) -> tuple[TaskCreate, IssueRef]:
        """Return the task for an open issue, and the issue it came from."""
        try:
            ref = IssueRef.parse(url)
            name = await asyncio.to_thread(
                self.profiles.name_for_github, ref.repository
            )
        except (SourceError, ProfileError) as error:
            raise IssueRejectedError(str(error)) from error
        try:
            issue = await self.github.issue(ref)
        except GitHubNotFoundError as error:
            raise IssueRejectedError(str(error)) from error
        except (GitHubAuthError, GitHubClientError) as error:
            raise IssueUnavailableError(str(error)) from error
        if issue.state != "open":
            raise IssueRejectedError(f"{ref.url} is {issue.state}, not open")
        return self._task(name, issue), ref

    @staticmethod
    def _task(repository: str, issue: Issue) -> TaskCreate:
        body = f"{issue.body}\n\nSource: {issue.ref.url}".strip()
        return TaskCreate(
            repository=repository,
            title=issue.title.replace("\x00", "")[:TITLE_MAX_LENGTH] or issue.ref.url,
            description=body.replace("\x00", "")[:DESCRIPTION_MAX_LENGTH],
        )
