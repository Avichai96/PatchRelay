"""Where a request's token comes from, apart from the code that sends the request."""

import asyncio
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import httpx
import jwt
from pydantic import SecretStr

from app.client.github_client.config import GitHubConfig
from app.client.github_client.constants import (
    APP_PERMISSIONS,
    JWT_BACKDATE_SECONDS,
    JWT_LIFETIME_SECONDS,
    REPOSITORY_PATTERN,
    TOKEN_REFRESH_MARGIN_SECONDS,
)
from app.client.github_client.exceptions import GitHubAuthError, GitHubClientError
from app.client.github_client.http import GitHubHttp


class TokenProvider(Protocol):
    """Hands out the token for one repository, owner/name.

    A GitHub App implementation returns a short-lived installation token; the token
    never leaves the integration, and no caller stores it.
    """

    async def token(self, repository: str) -> str: ...


class StaticTokenProvider:
    """Returns one configured token, or none when the owner set none."""

    def __init__(self, token: SecretStr | None) -> None:
        self._token = token

    async def token(self, repository: str) -> str:
        value = self._token.get_secret_value() if self._token else ""
        if not value:
            raise GitHubAuthError(f"there is no GitHub token for {repository}")
        return value


@dataclass(frozen=True)
class _Minted:
    """An installation token and the moment GitHub stops honouring it."""

    value: str
    expires_at: float


class AppTokenProvider:
    """Mints a short-lived installation token for one repository, as a GitHub App.

    The token is narrowed to that repository and to the permissions the work needs,
    kept in memory until shortly before it expires, and never written anywhere. The
    private key is read from its file each time a token is minted, and neither its
    text nor its path appears in an error.
    """

    def __init__(
        self,
        config: GitHubConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        now: Callable[[], float] = time.time,
    ) -> None:
        self.config = config
        self.http = GitHubHttp(config, transport)
        self.now = now
        self._cache: dict[str, _Minted] = {}
        self._installations: dict[str, int] = {}
        self._lock = asyncio.Lock()

    async def token(self, repository: str) -> str:
        if not re.fullmatch(REPOSITORY_PATTERN, repository):
            raise GitHubAuthError("the repository name is not owner/name")
        # One caller mints while the others wait, so a burst makes one request.
        async with self._lock:
            cached = self._cache.get(repository)
            if cached and cached.expires_at - TOKEN_REFRESH_MARGIN_SECONDS > self.now():
                return cached.value
            minted = await self._mint(repository)
            self._cache[repository] = minted
            return minted.value

    async def _mint(self, repository: str) -> _Minted:
        app_jwt = await self._app_jwt()
        installation = await self._installation(repository, app_jwt)
        _, name = repository.split("/", 1)
        payload = await self.http.send(
            "POST",
            f"/app/installations/{installation}/access_tokens",
            app_jwt,
            body={"repositories": [name], "permissions": APP_PERMISSIONS},
        )
        if not isinstance(payload, dict):
            raise GitHubClientError("GitHub gave an unusable installation token")
        value, expires = payload.get("token"), payload.get("expires_at")
        if not isinstance(value, str) or not isinstance(expires, str):
            raise GitHubClientError("GitHub gave an unusable installation token")
        try:
            expires_at = datetime.fromisoformat(expires).timestamp()
        except ValueError as error:
            raise GitHubClientError("GitHub gave an unusable expiry") from error
        return _Minted(value, expires_at)

    async def _installation(self, repository: str, app_jwt: str) -> int:
        if self.config.app_installation_id is not None:
            return self.config.app_installation_id
        if repository in self._installations:
            return self._installations[repository]
        payload = await self.http.send(
            "GET", f"/repos/{repository}/installation", app_jwt
        )
        found = payload.get("id") if isinstance(payload, dict) else None
        if not isinstance(found, int):
            raise GitHubClientError("GitHub gave an unusable installation")
        self._installations[repository] = found
        return found

    async def _app_jwt(self) -> str:
        path = self.config.app_private_key_file
        if path is None or not self.config.app_id:
            raise GitHubAuthError("the GitHub App is not configured")
        try:
            key = await asyncio.to_thread(path.read_text, encoding="utf-8")
        except OSError as error:
            raise GitHubAuthError(
                "the GitHub App private key cannot be read"
            ) from error
        issued = int(self.now())
        claims = {
            "iat": issued - JWT_BACKDATE_SECONDS,
            "exp": issued + JWT_LIFETIME_SECONDS,
            "iss": self.config.app_id,
        }
        try:
            return jwt.encode(claims, key, algorithm="RS256")
        except (jwt.PyJWTError, ValueError, TypeError) as error:
            # The error names no key text; this message must not either.
            raise GitHubAuthError("the GitHub App private key is not usable") from error
