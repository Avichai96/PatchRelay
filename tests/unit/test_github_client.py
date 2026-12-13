"""The GitHub client and the issue URL it is given."""

import httpx
import pytest
from pydantic import SecretStr

from app.client.github_client import (
    GitHubAuthError,
    GitHubClient,
    GitHubClientError,
    GitHubConfig,
    GitHubNotFoundError,
    StaticTokenProvider,
)
from app.modules.execution.domain.source import IssueRef, SourceError

REF = IssueRef(repository="owner/demo", number=7)


TOKEN = "t0ken"  # noqa: S105 - a made-up value for the mock


def _client(handler, token: str | None = TOKEN) -> GitHubClient:
    config = GitHubConfig(api_url="https://api.test", token=token)
    return GitHubClient(
        config,
        StaticTokenProvider(SecretStr(token) if token else None),
        transport=httpx.MockTransport(handler),
    )


def _answer(status: int, payload: dict | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=payload or {})

    return handler


@pytest.mark.parametrize(
    ("url", "repository", "number"),
    [
        ("https://github.com/owner/demo/issues/7", "owner/demo", 7),
        ("  https://github.com/Owner/De-mo.x/issues/12 ", "Owner/De-mo.x", 12),
    ],
)
def test_an_issue_url_names_its_repository_and_number(url, repository, number) -> None:
    ref = IssueRef.parse(url)
    assert (ref.repository, ref.number) == (repository, number)
    assert ref.url == f"https://github.com/{repository}/issues/{number}"


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/owner/demo/issues/7",
        "https://github.com.evil.test/owner/demo/issues/7",
        "https://evil.test/https://github.com/owner/demo/issues/7",
        "https://github.com/owner/demo/pull/7",
        "https://github.com/owner/demo/issues/0",
        "https://github.com/owner/demo/issues/7?x=1",
        "https://github.com/owner/demo/issues/7#c",
        "https://github.com/owner/demo/issues/7/../8",
        "https://github.com/owner/issues/7",
        "",
    ],
)
def test_anything_else_is_not_an_issue(url) -> None:
    with pytest.raises(SourceError):
        IssueRef.parse(url)


async def test_an_issue_is_read_with_the_token_and_api_version() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200, json={"title": "Bug", "body": "text", "state": "open"}
        )

    issue = await _client(handler).issue(REF)

    assert (issue.title, issue.body, issue.state) == ("Bug", "text", "open")
    assert seen[0].url.path == "/repos/owner/demo/issues/7"
    assert seen[0].headers["Authorization"] == "Bearer t0ken"
    assert seen[0].headers["X-GitHub-Api-Version"] == "2022-11-28"


async def test_a_pull_request_is_not_an_issue() -> None:
    payload = {"title": "PR", "state": "open", "pull_request": {"url": "x"}}
    with pytest.raises(GitHubNotFoundError):
        await _client(_answer(200, payload)).issue(REF)


async def test_a_missing_body_is_empty_and_a_long_one_is_cut() -> None:
    empty = await _client(_answer(200, {"title": "T", "body": None})).issue(REF)
    long = await _client(_answer(200, {"title": "T", "body": "x" * 50_000})).issue(REF)
    assert empty.body == ""
    assert len(long.body) == 20_000


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (404, GitHubNotFoundError),
        (401, GitHubAuthError),
        (403, GitHubAuthError),
        (500, GitHubClientError),
    ],
)
async def test_a_refusal_becomes_a_typed_error_without_the_response_text(
    status, error
) -> None:
    with pytest.raises(error) as raised:
        await _client(_answer(status, {"message": "SECRET-DETAIL"})).issue(REF)
    assert "SECRET-DETAIL" not in str(raised.value)
    assert "t0ken" not in str(raised.value)


async def test_without_a_token_nothing_is_sent() -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={})

    with pytest.raises(GitHubAuthError):
        await _client(handler, token=None).issue(REF)
    assert sent == []


async def test_a_network_failure_is_a_client_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    with pytest.raises(GitHubClientError):
        await _client(handler).issue(REF)


@pytest.mark.parametrize("title", [5, "", "   ", None])
async def test_an_issue_needs_a_text_title(title) -> None:
    with pytest.raises(GitHubClientError):
        await _client(_answer(200, {"title": title, "state": "open"})).issue(REF)
