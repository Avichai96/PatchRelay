"""Publishing an approved commit: a push and one draft pull request, repeatably."""

import json
import subprocess
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from app.client.git_client import GitClient
from app.client.github_client import (
    GitHubClient,
    GitHubClientError,
    GitHubConfig,
    StaticTokenProvider,
)
from app.modules.execution.domain.snapshot import RunSnapshot, TaskSpec
from app.modules.execution.domain.source import IssueRef
from app.modules.execution.domain.types import RunStatus, StageOutcome
from app.modules.execution.run_worker.publisher import Publisher

TOKEN = "s3cret-token"  # noqa: S105 - a made-up value
SLUG = "owner/demo"
BRANCH = "patchrelay/fix-add"


class FakeApi:
    """The two pull request routes of GitHub, answering from a list."""

    def __init__(self, *, create: int = 201) -> None:
        self.pulls: list[dict] = []
        self.requests: list[httpx.Request] = []
        self.create = create

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "GET":
            head = request.url.params["head"]
            found = [p for p in self.pulls if p["head"]["label"] == head]
            return httpx.Response(200, json=found)
        if self.create != 201:
            return httpx.Response(self.create, json={"message": "no"})
        body = json.loads(request.content)
        pull = {
            "number": len(self.pulls) + 1,
            "html_url": f"https://github.com/{SLUG}/pull/{len(self.pulls) + 1}",
            "draft": body["draft"],
            "state": "open",
            "head": {"label": f"owner:{body['head']}"},
            "sent": body,
        }
        self.pulls.append(pull)
        return httpx.Response(201, json=pull)


def _git(path: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args],  # noqa: S607
        cwd=path,
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> tuple[Path, str]:
    path = tmp_path / "work"
    path.mkdir()
    for args in (
        ("init", "--quiet", "--initial-branch", "main"),
        ("config", "user.name", "Owner"),
        ("config", "user.email", "owner@example.invalid"),
    ):
        _git(path, *args)
    (path / "a.txt").write_text("one\n")
    _git(path, "add", "--all")
    _git(path, "commit", "--quiet", "-m", "chore: start")
    (path / "a.txt").write_text("two\n")
    _git(path, "commit", "--quiet", "-am", "fix: change")
    return path, _git(path, "rev-parse", "HEAD")


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare = tmp_path / "remotes" / "owner" / "demo.git"
    bare.parent.mkdir(parents=True)
    _git(bare.parent, "init", "--quiet", "--bare", bare.name)
    return bare


def _publisher(tmp_path: Path, api: FakeApi, token: str = TOKEN) -> Publisher:
    config = GitHubConfig(
        api_url="https://api.test", git_url=f"file://{tmp_path / 'remotes'}"
    )
    github = GitHubClient(
        config,
        StaticTokenProvider(SecretStr(token)),
        transport=httpx.MockTransport(api),
    )
    return Publisher(GitClient(), github)


def _snapshot() -> RunSnapshot:
    task = TaskSpec(
        title="Fix add()",
        repository="demo",
        source="github",
        issue=IssueRef(repository=SLUG, number=7),
    )
    return RunSnapshot(
        run_id=uuid4(),
        task=task,
        status=RunStatus.RUNNING,
        stage=None,
        branch=BRANCH,
    )


async def _publish(publisher: Publisher, path: Path, sha: str):
    return await publisher.publish(
        _snapshot(), repository=path, github=SLUG, base="main", head_sha=sha
    )


async def test_publishing_pushes_the_commit_and_opens_one_draft(
    tmp_path, repo, remote
) -> None:
    path, sha = repo
    api = FakeApi()

    result = await _publish(_publisher(tmp_path, api), path, sha)

    assert result.outcome is StageOutcome.PASSED
    assert _git(remote, "rev-parse", f"refs/heads/{BRANCH}") == sha
    assert len(api.pulls) == 1
    sent = api.pulls[0]["sent"]
    assert (sent["draft"], sent["base"], sent["head"]) == (True, "main", BRANCH)
    assert sent["body"].startswith("Closes #7")
    assert result.pull_request is not None
    assert result.pull_request.url in result.summary
    assert TOKEN not in result.summary


async def test_publishing_again_changes_nothing(tmp_path, repo, remote) -> None:
    path, sha = repo
    api = FakeApi()
    publisher = _publisher(tmp_path, api)

    await _publish(publisher, path, sha)
    again = await _publish(publisher, path, sha)

    assert again.outcome is StageOutcome.PASSED
    assert len(api.pulls) == 1
    assert [r.method for r in api.requests].count("POST") == 1


async def test_a_run_that_stopped_after_the_push_opens_exactly_one_pull(
    tmp_path, repo, remote
) -> None:
    path, sha = repo
    _git(path, "push", "--quiet", str(remote), f"{sha}:refs/heads/{BRANCH}")
    api = FakeApi()

    await _publish(_publisher(tmp_path, api), path, sha)

    assert len(api.pulls) == 1


async def test_a_branch_that_is_someone_elses_blocks_the_run(
    tmp_path, repo, remote
) -> None:
    path, sha = repo
    _git(path, "push", "--quiet", str(remote), f"{sha}~1:refs/heads/{BRANCH}")
    api = FakeApi()

    result = await _publish(_publisher(tmp_path, api), path, sha)

    assert result.outcome is StageOutcome.BLOCKED
    assert _git(remote, "rev-parse", f"refs/heads/{BRANCH}") != sha
    assert api.pulls == []


@pytest.mark.parametrize("status", [401, 403, 404, 422])
async def test_a_refusal_blocks_the_run_without_the_token(
    tmp_path, repo, remote, status
) -> None:
    path, sha = repo

    result = await _publish(_publisher(tmp_path, FakeApi(create=status)), path, sha)

    assert result.outcome is StageOutcome.BLOCKED
    assert str(status) in result.summary
    assert TOKEN not in result.summary


async def test_a_failure_of_github_is_raised_so_the_stage_retries(
    tmp_path, repo, remote
) -> None:
    path, sha = repo

    with pytest.raises(GitHubClientError):
        await _publish(_publisher(tmp_path, FakeApi(create=502)), path, sha)


async def test_a_failed_push_does_not_leak_the_token(tmp_path, repo) -> None:
    path, sha = repo
    publisher = _publisher(tmp_path, FakeApi())

    with pytest.raises(Exception, match="git") as raised:
        await _publish(publisher, path, sha)

    assert TOKEN not in str(raised.value)
