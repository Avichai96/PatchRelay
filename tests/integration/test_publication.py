"""An approved issue run is pushed and opened as one draft pull request."""

import subprocess
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from tests.github import FakeGitHub
from tests.integration.conftest import Api
from tests.integration.test_acceptance import approve

TOKEN = "fake-token-value"  # noqa: S105 - a made-up value
ISSUE = "/repos/owner/demo/issues/7"
OPEN = {"title": "Fix add()", "body": "add(2, 3) must be 5", "state": "open"}
URL = "https://github.com/owner/demo/issues/7"


@pytest.fixture
def github() -> Iterator[FakeGitHub]:
    server = FakeGitHub({ISSUE: OPEN})
    yield server
    server.close()


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare = tmp_path / "remotes" / "owner" / "demo.git"
    bare.parent.mkdir(parents=True)
    subprocess.run(
        ["git", "init", "--quiet", "--bare", str(bare)],  # noqa: S607
        check=True,
    )
    return bare


@pytest.fixture
def env(github: FakeGitHub, remote: Path) -> dict[str, str]:
    return {
        "GITHUB_API_URL": github.url,
        "GITHUB_GIT_URL": f"file://{remote.parent.parent}",
        "GITHUB_TOKEN": TOKEN,
    }


def _import(client: httpx.Client) -> httpx.Response:
    return client.post("/tasks/from-issue", json={"url": URL})


def test_an_approved_issue_run_opens_one_draft_pull_request(
    stack, github, remote, env
) -> None:
    client = httpx.Client(base_url=stack.api(env), timeout=10)
    stack.worker("solo", delay=0.1, extra=env)
    run_id = _import(client).json()["run_id"]

    run = approve_run(client, run_id)

    assert run["status"] == "completed"
    assert len(github.pulls) == 1
    pull = github.pulls[0]
    assert pull["sent"]["draft"] is True
    assert pull["sent"]["body"].startswith("Closes #7")
    assert run["snapshot"]["result"]["pull_request_url"] == pull["html_url"]
    branch = run["snapshot"]["branch"]
    pushed = subprocess.run(
        ["git", "rev-parse", f"refs/heads/{branch}"],  # noqa: S607
        cwd=remote,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert pushed == run["snapshot"]["head_sha"]
    # The token reached GitHub's API only as a bearer header, never into the log.
    assert all(auth == f"Bearer {TOKEN}" for _, auth in github.requests)
    assert TOKEN not in stack.log("solo")
    assert TOKEN not in str(run)


def approve_run(client: httpx.Client, run_id: str) -> dict:
    api = Api(str(client.base_url))
    try:
        return approve(api, run_id)
    finally:
        api.client.close()


def test_an_issue_with_an_active_run_is_refused_until_it_finishes(
    stack, github, env
) -> None:
    client = httpx.Client(base_url=stack.api(env), timeout=10)
    first = _import(client)
    assert first.status_code == 201

    second = _import(client)
    assert second.status_code == 409
    assert first.json()["run_id"] in second.text

    stack.worker("solo", delay=0.05, extra=env)
    approve_run(client, first.json()["run_id"])
    assert _import(client).status_code == 201


def test_a_local_task_never_calls_github(api, stack, github, env) -> None:
    stack.worker("solo", delay=0.05, extra=env)
    approve(api, api.submit())

    assert github.requests == []
    assert github.pulls == []
