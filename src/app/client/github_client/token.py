"""Where a request's token comes from, apart from the code that sends the request."""

from typing import Protocol

from pydantic import SecretStr

from app.client.github_client.exceptions import GitHubAuthError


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
