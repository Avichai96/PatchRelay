"""GitHub's REST API with httpx, authorised per repository by a TokenProvider."""

from typing import Any

import httpx

from app.client.github_client.config import GitHubConfig
from app.client.github_client.constants import MAX_BODY_CHARS
from app.client.github_client.exceptions import (
    GitHubClientError,
    GitHubNotFoundError,
)
from app.client.github_client.http import GitHubHttp
from app.client.github_client.token import (
    AppTokenProvider,
    StaticTokenProvider,
    TokenProvider,
)
from app.modules.execution.domain.source import Issue, IssueRef, PullRequest


class GitHubClient:
    """Reads issues and opens draft pull requests, authorised per repository."""

    def __init__(
        self,
        config: GitHubConfig | None = None,
        tokens: TokenProvider | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config or GitHubConfig()
        self.http = GitHubHttp(self.config, transport)
        self.tokens = tokens or self._default_tokens(transport)

    def _default_tokens(
        self, transport: httpx.AsyncBaseTransport | None
    ) -> TokenProvider:
        """Return the App's tokens when an App is configured, else the static one."""
        if self.config.uses_app:
            return AppTokenProvider(self.config, transport=transport)
        return StaticTokenProvider(self.config.token)

    async def issue(self, ref: IssueRef) -> Issue:
        """Read one issue; a pull request's number is refused, since it is not one."""
        path = f"/repos/{ref.repository}/issues/{ref.number}"
        try:
            payload = await self._get(ref.repository, path)
        except (OSError, ValueError) as error:
            raise GitHubClientError("the issue could not be read") from error
        if "pull_request" in payload:
            raise GitHubNotFoundError(f"{ref.url} is a pull request, not an issue")
        title = payload.get("title")
        if not isinstance(title, str) or not title.strip():
            raise GitHubClientError("the issue has no title")
        body = payload.get("body")
        return Issue(
            ref=ref,
            title=title,
            body=(body if isinstance(body, str) else "")[:MAX_BODY_CHARS],
            state=str(payload.get("state", "")),
        )

    async def token(self, repository: str) -> str:
        """Return the token to push to a repository with; it is never stored."""
        try:
            return await self.tokens.token(repository)
        except OSError as error:
            raise GitHubClientError("the token could not be read") from error

    def remote_url(self, repository: str) -> str:
        """Where git pushes a repository's branches."""
        return f"{self.config.git_url.rstrip('/')}/{repository}.git"

    async def find_pull_request(
        self, repository: str, branch: str, base: str
    ) -> PullRequest | None:
        """Return the pull request from a branch into a base, in any state, if any."""
        owner = repository.split("/", 1)[0]
        try:
            payload = await self._request(
                "GET",
                repository,
                f"/repos/{repository}/pulls",
                params={"head": f"{owner}:{branch}", "base": base, "state": "all"},
            )
        except (OSError, ValueError) as error:
            raise GitHubClientError(
                "the pull request could not be looked up"
            ) from error
        found = payload if isinstance(payload, list) else []
        return self._pull_request(found[0]) if found else None

    async def open_pull_request(
        self, repository: str, *, branch: str, base: str, title: str, body: str
    ) -> PullRequest:
        """Open a draft pull request; it stays a draft until a person advances it."""
        try:
            payload = await self._request(
                "POST",
                repository,
                f"/repos/{repository}/pulls",
                body={
                    "title": title,
                    "head": branch,
                    "base": base,
                    "body": body,
                    "draft": True,
                },
            )
        except (OSError, ValueError) as error:
            raise GitHubClientError("the pull request could not be opened") from error
        return self._pull_request(payload)

    @staticmethod
    def _pull_request(payload: object) -> PullRequest:
        if not isinstance(payload, dict):
            raise GitHubClientError("GitHub gave no pull request")
        number, url = payload.get("number"), payload.get("html_url")
        if not isinstance(number, int) or not isinstance(url, str):
            raise GitHubClientError("GitHub gave an unusable pull request")
        return PullRequest(
            number=number,
            url=url,
            draft=bool(payload.get("draft")),
            state=str(payload.get("state", "")),
        )

    async def _get(self, repository: str, path: str) -> dict[str, object]:
        payload = await self._request("GET", repository, path)
        if not isinstance(payload, dict):
            raise GitHubClientError("GitHub gave an unusable answer")
        return payload

    async def _request(
        self,
        method: str,
        repository: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
    ) -> object:
        token = await self.tokens.token(repository)
        return await self.http.send(method, path, token, params=params, body=body)
