"""One HTTP exchange with GitHub's REST API, and what each status means."""

from http import HTTPStatus
from typing import Any

import httpx

from app.client.github_client.config import GitHubConfig
from app.client.github_client.constants import API_VERSION, MEDIA_TYPE
from app.client.github_client.exceptions import (
    GitHubAuthError,
    GitHubClientError,
    GitHubNotFoundError,
    GitHubRejectedError,
)


class GitHubHttp:
    """Sends a request with a bearer credential and turns a refusal into an error.

    The credential is an installation or personal token, or an App's JWT; this class
    neither knows which nor keeps it.
    """

    def __init__(
        self, config: GitHubConfig, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.config = config
        self.transport = transport

    async def send(
        self,
        method: str,
        path: str,
        credential: str,
        *,
        params: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
    ) -> object:
        headers = {
            "Authorization": f"Bearer {credential}",
            "Accept": MEDIA_TYPE,
            "X-GitHub-Api-Version": API_VERSION,
        }
        try:
            async with httpx.AsyncClient(
                base_url=self.config.api_url,
                timeout=self.config.timeout_seconds,
                transport=self.transport,
            ) as http:
                response = await http.request(
                    method, path, headers=headers, params=params, json=body
                )
            payload = response.json() if response.content else {}
        except (httpx.HTTPError, ValueError) as error:
            raise GitHubClientError("GitHub could not be reached") from error
        if response.status_code == HTTPStatus.NOT_FOUND:
            raise GitHubNotFoundError(f"GitHub answered {response.status_code}")
        if response.status_code in {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN}:
            raise GitHubAuthError(f"GitHub answered {response.status_code}")
        if response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY:
            raise GitHubRejectedError(f"GitHub answered {response.status_code}")
        if response.is_error:
            raise GitHubClientError(f"GitHub answered {response.status_code}")
        return payload
