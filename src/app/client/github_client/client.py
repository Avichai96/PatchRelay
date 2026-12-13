"""GitHub's REST API with httpx, authorised per repository by a TokenProvider."""

from http import HTTPStatus

import httpx

from app.client.github_client.config import GitHubConfig
from app.client.github_client.constants import API_VERSION, MAX_BODY_CHARS, MEDIA_TYPE
from app.client.github_client.exceptions import (
    GitHubAuthError,
    GitHubClientError,
    GitHubNotFoundError,
)
from app.client.github_client.token import StaticTokenProvider, TokenProvider
from app.modules.execution.domain.source import Issue, IssueRef


class GitHubClient:
    """Reads issues now; it is also where pull requests will be published."""

    def __init__(
        self,
        config: GitHubConfig | None = None,
        tokens: TokenProvider | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config or GitHubConfig()
        self.tokens = tokens or StaticTokenProvider(self.config.token)
        self.transport = transport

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

    async def _get(self, repository: str, path: str) -> dict[str, object]:
        token = await self.tokens.token(repository)
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": MEDIA_TYPE,
            "X-GitHub-Api-Version": API_VERSION,
        }
        try:
            async with httpx.AsyncClient(
                base_url=self.config.api_url,
                timeout=self.config.timeout_seconds,
                transport=self.transport,
            ) as http:
                response = await http.get(path, headers=headers)
            payload = response.json() if response.content else {}
        except (httpx.HTTPError, ValueError) as error:
            raise GitHubClientError("GitHub could not be reached") from error
        if response.status_code == HTTPStatus.NOT_FOUND:
            raise GitHubNotFoundError(f"GitHub answered {response.status_code}")
        if response.status_code in {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN}:
            raise GitHubAuthError(f"GitHub answered {response.status_code}")
        if response.is_error or not isinstance(payload, dict):
            raise GitHubClientError(f"GitHub answered {response.status_code}")
        return payload
