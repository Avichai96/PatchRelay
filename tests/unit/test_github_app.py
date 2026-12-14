"""A GitHub App mints narrow, short-lived installation tokens and keeps them quiet."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.client.github_client import (
    AppTokenProvider,
    GitHubAuthError,
    GitHubClient,
    GitHubConfig,
    GitHubNotFoundError,
)
from app.modules.execution.domain.source import IssueRef

REPOSITORY = "owner/name"
NOW = 1_800_000_000.0
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC = KEY.public_key()


def expiry(seconds: float) -> str:
    moment = datetime.fromtimestamp(NOW + seconds, UTC)
    return moment.isoformat().replace("+00:00", "Z")


class FakeApi:
    """Answers the App endpoints and records every request."""

    def __init__(self, *, installation: int = 99, lifetime: float = 3600) -> None:
        self.requests: list[httpx.Request] = []
        self.installation = installation
        self.lifetime = lifetime
        self.minted = 0
        self.mint_status = 201
        self.install_status = 200

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path.endswith("/installation"):
            if self.install_status != 200:
                return httpx.Response(self.install_status, json={})
            return httpx.Response(200, json={"id": self.installation})
        if path.endswith("/access_tokens"):
            if self.mint_status != 201:
                return httpx.Response(self.mint_status, json={})
            self.minted += 1
            return httpx.Response(
                201,
                json={
                    "token": f"ghs_{self.minted}",
                    "expires_at": expiry(self.lifetime),
                },
            )
        return httpx.Response(200, json={"title": "t", "body": "b", "state": "open"})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


@pytest.fixture
def key_file(tmp_path: Path) -> Path:
    path = tmp_path / "app.pem"
    path.write_bytes(
        KEY.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return path


def provider(
    api: FakeApi, key_file: Path, *, installation: int | None = None, clock=None
):
    config = GitHubConfig(
        app_id="12345",
        app_private_key_file=key_file,
        app_installation_id=installation,
    )
    return AppTokenProvider(config, transport=api.transport, now=clock or (lambda: NOW))


async def test_the_app_authenticates_with_a_short_lived_signed_jwt(key_file) -> None:
    api = FakeApi()
    await provider(api, key_file).token(REPOSITORY)

    bearer = api.requests[0].headers["Authorization"].removeprefix("Bearer ")
    claims = jwt.decode(
        bearer,
        PUBLIC,
        algorithms=["RS256"],
        options={"verify_exp": False, "verify_iat": False},
    )
    assert claims["iss"] == "12345"
    assert 0 < claims["exp"] - claims["iat"] <= 600
    assert claims["iat"] < NOW


async def test_the_token_is_narrowed_to_one_repository_and_three_permissions(
    key_file,
) -> None:
    api = FakeApi()
    token = await provider(api, key_file).token(REPOSITORY)

    mint = next(r for r in api.requests if r.url.path.endswith("/access_tokens"))
    assert token == "ghs_1"  # noqa: S105 - the fake API's token
    assert mint.url.path == "/app/installations/99/access_tokens"
    assert json.loads(mint.content) == {
        "repositories": ["name"],
        "permissions": {
            "contents": "write",
            "pull_requests": "write",
            "issues": "read",
        },
    }


async def test_a_configured_installation_is_not_looked_up(key_file) -> None:
    api = FakeApi()
    await provider(api, key_file, installation=7).token(REPOSITORY)

    assert [r.url.path for r in api.requests] == ["/app/installations/7/access_tokens"]


async def test_the_installation_is_found_once_per_repository(key_file) -> None:
    api = FakeApi(lifetime=100)
    clock = {"now": NOW}
    tokens = provider(api, key_file, clock=lambda: clock["now"])
    await tokens.token(REPOSITORY)
    clock["now"] += 200  # past the refresh margin, so it mints again
    await tokens.token(REPOSITORY)

    lookups = [r for r in api.requests if r.url.path.endswith("/installation")]
    assert len(lookups) == 1
    assert api.minted == 2


async def test_a_token_is_reused_until_shortly_before_it_expires(key_file) -> None:
    api = FakeApi(lifetime=3600)
    clock = {"now": NOW}
    tokens = provider(api, key_file, clock=lambda: clock["now"])

    assert await tokens.token(REPOSITORY) == await tokens.token(REPOSITORY) == "ghs_1"
    clock["now"] += 3600 - 299  # inside the five-minute margin
    assert await tokens.token(REPOSITORY) == "ghs_2"


async def test_a_burst_of_callers_mints_one_token(key_file) -> None:
    api = FakeApi()
    tokens = provider(api, key_file)

    results = await asyncio.gather(*(tokens.token(REPOSITORY) for _ in range(5)))

    assert set(results) == {"ghs_1"}
    assert api.minted == 1


async def test_each_repository_gets_its_own_token(key_file) -> None:
    api = FakeApi()
    tokens = provider(api, key_file)

    assert await tokens.token("owner/a") != await tokens.token("owner/b")


async def test_an_app_that_is_not_installed_there_is_refused(key_file) -> None:
    api = FakeApi()
    api.install_status = 404
    with pytest.raises(GitHubNotFoundError):
        await provider(api, key_file).token(REPOSITORY)


async def test_a_rejected_app_is_an_auth_error(key_file) -> None:
    api = FakeApi()
    api.mint_status = 401
    with pytest.raises(GitHubAuthError):
        await provider(api, key_file).token(REPOSITORY)


@pytest.mark.parametrize("name", ["", "no-slash", "a/b/c", "../x/y", "a b/c"])
async def test_a_malformed_repository_never_reaches_github(key_file, name: str) -> None:
    api = FakeApi()
    with pytest.raises(GitHubAuthError):
        await provider(api, key_file).token(name)
    assert api.requests == []


async def test_a_missing_key_file_says_so_without_naming_the_path(tmp_path) -> None:
    missing = tmp_path / "secret-location" / "app.pem"
    with pytest.raises(GitHubAuthError) as caught:
        await provider(FakeApi(), missing).token(REPOSITORY)
    assert "secret-location" not in str(caught.value)


async def test_a_key_that_is_not_a_key_does_not_leak_its_text(tmp_path) -> None:
    path = tmp_path / "app.pem"
    path.write_text("not-a-real-key-SECRET-TEXT")
    with pytest.raises(GitHubAuthError) as caught:
        await provider(FakeApi(), path).token(REPOSITORY)
    assert "SECRET-TEXT" not in str(caught.value)
    assert "SECRET-TEXT" not in repr(caught.value.__cause__)


async def test_the_client_uses_the_app_and_ignores_the_static_token(key_file) -> None:
    api = FakeApi()
    config = GitHubConfig(
        app_id="1",
        app_private_key_file=key_file,
        token="ghp_personal",  # noqa: S106 - a test value
    )
    client = GitHubClient(config, transport=api.transport)

    await client.issue(IssueRef.parse("https://github.com/owner/name/issues/3"))

    sent = api.requests[-1].headers["Authorization"]
    assert sent == "Bearer ghs_1"
    assert "ghp_personal" not in " ".join(
        r.headers["Authorization"] for r in api.requests
    )


async def test_without_an_app_the_client_uses_the_static_token() -> None:
    api = FakeApi()
    config = GitHubConfig(token="ghp_personal")  # noqa: S106 - a test value
    client = GitHubClient(config, transport=api.transport)

    await client.issue(IssueRef.parse("https://github.com/owner/name/issues/3"))

    assert api.requests[-1].headers["Authorization"] == "Bearer ghp_personal"
