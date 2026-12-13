"""POST /tasks/from-issue turns an issue of a registered repository into a run."""

from collections.abc import Iterator

import httpx
import pytest

from tests.github import FakeGitHub

ISSUE = "/repos/owner/demo/issues/7"
OPEN = {"title": "Fix add()", "body": "add(2, 3) must be 5", "state": "open"}


@pytest.fixture
def github() -> Iterator[FakeGitHub]:
    server = FakeGitHub(
        {
            ISSUE: OPEN,
            "/repos/owner/demo/issues/8": {**OPEN, "state": "closed"},
            "/repos/owner/demo/issues/9": {**OPEN, "pull_request": {"url": "x"}},
        }
    )
    yield server
    server.close()


@pytest.fixture
def importing(stack, github):
    url = stack.api({"GITHUB_API_URL": github.url, "GITHUB_TOKEN": "fake-token-value"})
    with httpx.Client(base_url=url, timeout=10) as client:
        yield client


def _import(client, number: int = 7, slug: str = "owner/demo"):
    url = f"https://github.com/{slug}/issues/{number}"
    return client.post("/tasks/from-issue", json={"url": url})


def test_an_open_issue_becomes_a_queued_run_that_links_back(importing, github) -> None:
    answer = _import(importing)

    assert answer.status_code == 201
    run = importing.get(f"/runs/{answer.json()['run_id']}").json()
    task = run["snapshot"]["task"]
    assert run["status"] == "queued"
    assert (task["source"], task["repository"]) == ("github", "demo")
    assert task["issue"] == {"repository": "owner/demo", "number": 7}
    assert task["title"] == "Fix add()"
    assert "https://github.com/owner/demo/issues/7" in task["description"]
    assert github.requests == [(ISSUE, "Bearer fake-token-value")]


@pytest.mark.parametrize(
    ("number", "slug"),
    [
        (8, "owner/demo"),  # closed
        (9, "owner/demo"),  # a pull request
        (99, "owner/demo"),  # not found
        (7, "someone/else"),  # not registered
    ],
)
def test_an_issue_that_cannot_be_a_task_is_refused(
    importing, github, number, slug
) -> None:
    answer = _import(importing, number, slug)

    assert answer.status_code == 422
    assert "fake-token-value" not in answer.text
    if slug == "someone/else":
        assert github.requests == []


def test_a_url_that_is_not_an_issue_never_reaches_github(importing, github) -> None:
    answer = importing.post(
        "/tasks/from-issue", json={"url": "https://evil.test/owner/demo/issues/7"}
    )

    assert answer.status_code == 422
    assert github.requests == []


def test_a_refused_token_is_a_bad_gateway(stack, github) -> None:
    url = stack.api({"GITHUB_API_URL": github.url, "GITHUB_TOKEN": ""})
    answer = httpx.post(
        f"{url}/tasks/from-issue",
        json={"url": "https://github.com/owner/demo/issues/7"},
        timeout=10,
    )
    assert answer.status_code == 502
