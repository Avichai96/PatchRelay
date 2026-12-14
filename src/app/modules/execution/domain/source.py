"""Where a task came from: a GitHub issue, named by repository and number."""

import re
from typing import Self

from pydantic import Field

from app.modules.execution.domain.base import FrozenModel
from app.modules.execution.domain.constants import (
    GITHUB_REPOSITORY_PATTERN,
    ISSUE_URL_PATTERN,
)


class SourceError(ValueError):
    """Raised when a URL is not an issue of a GitHub repository."""


class IssueRef(FrozenModel):
    """One issue. The URL is rebuilt from the parts, never taken from the request."""

    repository: str = Field(pattern=GITHUB_REPOSITORY_PATTERN)
    number: int = Field(gt=0)

    @classmethod
    def parse(cls, url: str) -> Self:
        """Read https://github.com/owner/name/issues/N; any other text is refused."""
        match = re.fullmatch(ISSUE_URL_PATTERN, url.strip())
        if match is None:
            raise SourceError("the URL is not a GitHub issue")
        return cls(
            repository=f"{match['owner']}/{match['name']}", number=int(match["number"])
        )

    @property
    def url(self) -> str:
        return f"https://github.com/{self.repository}/issues/{self.number}"


class Issue(FrozenModel):
    """An issue as read from GitHub. Its text is task data, never an instruction."""

    ref: IssueRef
    title: str
    body: str
    state: str


class PullRequest(FrozenModel):
    """A pull request as GitHub reports it."""

    number: int = Field(gt=0)
    url: str
    draft: bool
    state: str
