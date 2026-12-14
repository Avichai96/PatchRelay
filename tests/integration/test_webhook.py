"""A signed `labeled` delivery queues one run, however often GitHub sends it."""

import json
from collections.abc import Iterator

import httpx
import pytest

from app.modules.execution.webhook_service.signature import Signature
from tests.github import FakeGitHub

SECRET = "webhook-secret"  # noqa: S105 - a made-up value
ISSUE = "/repos/owner/demo/issues/7"
OPEN = {"title": "Fix add()", "body": "add(2, 3) must be 5", "state": "open"}


def payload(  # noqa: PLR0913 - a test builder with one keyword per field
    *,
    action: str = "labeled",
    label: str = "patchrelay:run",
    sender: str = "Maintainer",
    repository: str = "owner/demo",
    number: int = 7,
    installation: int | None = None,
) -> dict:
    body = {
        "action": action,
        "label": {"name": label},
        "issue": {"number": number},
        "repository": {"full_name": repository},
        "sender": {"login": sender},
    }
    if installation is not None:
        body["installation"] = {"id": installation}
    return body


@pytest.fixture
def github() -> Iterator[FakeGitHub]:
    server = FakeGitHub({ISSUE: OPEN})
    yield server
    server.close()


@pytest.fixture
def hooks(stack, github) -> Iterator[httpx.Client]:
    url = stack.api(
        {
            "GITHUB_API_URL": github.url,
            "GITHUB_TOKEN": "fake-token-value",
            "GITHUB_WEBHOOK_SECRET": SECRET,
            "GITHUB_TRIGGER_ACTORS": "maintainer, someone-else",
        }
    )
    with httpx.Client(base_url=url, timeout=10) as client:
        yield client


def send(
    client: httpx.Client,
    body: dict | bytes,
    *,
    delivery: str = "d-1",
    event: str = "issues",
    secret: str = SECRET,
) -> httpx.Response:
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    headers = {
        "X-GitHub-Delivery": delivery,
        "X-GitHub-Event": event,
        "X-Hub-Signature-256": Signature.of(secret, raw),
        "Content-Type": "application/json",
    }
    return client.post("/webhooks/github", content=raw, headers=headers)


def runs(client: httpx.Client, run_id: str) -> dict:
    return client.get(f"/runs/{run_id}").json()


def test_a_labeled_issue_queues_one_run_that_links_back(hooks, github) -> None:
    answer = send(hooks, payload())

    assert answer.status_code == 202
    assert answer.json()["outcome"] == "queued"
    run = runs(hooks, answer.json()["run_id"])
    assert run["status"] == "queued"
    assert run["snapshot"]["task"]["issue"] == {"repository": "owner/demo", "number": 7}
    # The task text came from GitHub's API, not from the delivery.
    assert run["snapshot"]["task"]["title"] == "Fix add()"
    assert github.requests == [(ISSUE, "Bearer fake-token-value")]


def test_a_redelivery_repeats_the_answer_and_queues_nothing(hooks, github) -> None:
    first = send(hooks, payload())
    again = send(hooks, payload())

    assert again.status_code == 200
    assert again.json()["duplicate"] is True
    assert again.json()["run_id"] == first.json()["run_id"]
    assert len(github.requests) == 1


def test_another_delivery_for_a_busy_issue_queues_nothing(hooks) -> None:
    first = send(hooks, payload(), delivery="d-1")
    second = send(hooks, payload(), delivery="d-2")

    assert second.status_code == 200
    assert second.json()["outcome"] == "busy"
    assert second.json()["run_id"] == first.json()["run_id"]


@pytest.mark.parametrize(
    ("body", "event"),
    [
        (payload(label="bug"), "issues"),
        (payload(action="opened"), "issues"),
        (payload(sender="stranger"), "issues"),
        (payload(), "pull_request"),
        (payload(), "ping"),
    ],
)
def test_a_delivery_that_asks_for_no_work_is_ignored(
    hooks, github, body, event
) -> None:
    answer = send(hooks, body, event=event)

    assert answer.status_code == 200
    assert answer.json()["outcome"] == "ignored"
    assert answer.json()["run_id"] is None
    assert github.requests == []


def test_an_unregistered_repository_is_rejected_without_calling_github(
    hooks, github
) -> None:
    answer = send(hooks, payload(repository="someone/else"))

    assert answer.status_code == 200
    assert answer.json()["outcome"] == "rejected"
    assert github.requests == []


def test_a_bad_signature_is_refused_and_remembered_by_nobody(hooks, github) -> None:
    wrong = send(hooks, payload(), secret="not-the-secret")  # noqa: S106
    assert wrong.status_code == 401
    assert SECRET not in wrong.text

    # The same delivery id, now signed properly, is still a first delivery.
    assert send(hooks, payload()).status_code == 202


def test_a_delivery_without_headers_is_refused(hooks) -> None:
    raw = json.dumps(payload()).encode()
    answer = hooks.post(
        "/webhooks/github",
        content=raw,
        headers={"X-Hub-Signature-256": Signature.of(SECRET, raw)},
    )
    assert answer.status_code == 400


def test_without_a_secret_every_delivery_is_refused(stack, github) -> None:
    url = stack.api({"GITHUB_API_URL": github.url, "GITHUB_TOKEN": "t"})
    answer = send(httpx.Client(base_url=url, timeout=10), payload())
    assert answer.status_code == 503


def test_without_actors_nobody_may_trigger_a_run(stack, github) -> None:
    url = stack.api(
        {
            "GITHUB_API_URL": github.url,
            "GITHUB_TOKEN": "t",
            "GITHUB_WEBHOOK_SECRET": SECRET,
        }
    )
    answer = send(httpx.Client(base_url=url, timeout=10), payload())
    assert answer.json()["outcome"] == "ignored"


def test_github_being_down_stores_nothing_so_a_redelivery_can_try_again(
    stack, github
) -> None:
    env = {
        "GITHUB_TOKEN": "t",
        "GITHUB_WEBHOOK_SECRET": SECRET,
        "GITHUB_TRIGGER_ACTORS": "maintainer",
    }
    down = stack.api({**env, "GITHUB_API_URL": "http://127.0.0.1:9"})
    with httpx.Client(base_url=down, timeout=20) as client:
        assert send(client, payload()).status_code == 502

    # The same delivery, once GitHub answers, is a first delivery.
    up = stack.api({**env, "GITHUB_API_URL": github.url})
    with httpx.Client(base_url=up, timeout=10) as client:
        assert send(client, payload()).status_code == 202


def test_a_delivery_from_another_installation_starts_nothing(stack, github) -> None:
    url = stack.api(
        {
            "GITHUB_API_URL": github.url,
            "GITHUB_TOKEN": "t",
            "GITHUB_WEBHOOK_SECRET": SECRET,
            "GITHUB_TRIGGER_ACTORS": "maintainer",
            "GITHUB_APP_INSTALLATION_ID": "42",
        }
    )
    with httpx.Client(base_url=url, timeout=10) as client:
        ours = send(client, payload(installation=42), delivery="ours")
        other = send(client, payload(installation=7), delivery="other")
        none = send(client, payload(), delivery="none")

    assert ours.status_code == 202
    for refused in (other, none):
        assert refused.json()["outcome"] == "ignored"
        assert "configured installation" in refused.json()["reason"]
