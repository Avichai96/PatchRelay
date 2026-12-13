"""The run flow against real API and worker processes with the fake provider."""

import json
import signal
import time
from datetime import datetime
from uuid import uuid4

STAGES = ["planning", "implementing", "checking", "reviewing", "delivering"]


def finished(run: dict) -> bool:
    return run["status"] in {"completed", "failed", "blocked"}


def settled(run: dict) -> bool:
    return finished(run) or run["status"] == "waiting_for_approval"


def approve(api, run_id: str) -> dict:
    run = api.wait(run_id, settled)
    assert run["status"] == "waiting_for_approval", run["snapshot"]
    assert api.decide(run_id).status_code == 200
    return api.wait(run_id, finished)


def in_stage(stage: str):
    return lambda run: run["stage"] == stage and run["snapshot"]["in_flight"]


def decode(events: list[dict]) -> list[dict]:
    return [json.loads(event["data"]) for event in events]


def of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event["type"] == kind]


def test_a_submitted_task_is_completed_by_a_worker(api, stack) -> None:
    stack.worker("solo", delay=0.1)
    run_id = api.submit()

    run = approve(api, run_id)

    assert run["status"] == "completed"
    assert run["lease_owner"] is None
    assert run["snapshot"]["result"]["provider"] == "fake:fake"
    assert [s["stage"] for s in run["snapshot"]["completed_steps"]] == STAGES
    usage = api.client.get(f"/runs/{run_id}/usage")
    assert usage.status_code == 200, usage.text
    assert usage.json()["calls"] >= len(STAGES) - 2
    assert usage.json()["estimated_cost"] is None
    assert api.client.get(f"/runs/{uuid4()}/usage").status_code == 404
    events = decode(api.events(run_id))
    assert [e["seq"] for e in events] == list(range(1, run["last_event_seq"] + 1))
    assert len(of_type(events, "run.completed")) == 1


def test_reconnecting_with_last_event_id_replays_what_was_missed(api, stack) -> None:
    stack.worker("solo", delay=0.5)
    run_id = api.submit()

    first = api.events(run_id, limit=3)
    assert [e["id"] for e in first] == [1, 2, 3]
    # Stay away while the run moves on, so there is something to miss.
    away = api.wait(run_id, lambda run: run["last_event_seq"] >= 6)
    assert not finished(away)
    approve(api, run_id)
    rest = api.events(run_id, after=3)

    run = api.run(run_id)
    assert run["status"] == "completed"
    ids = [e["id"] for e in first + rest]
    assert ids == list(range(1, run["last_event_seq"] + 1))
    assert decode(first + rest) == decode(api.events(run_id))


def test_a_stream_resumed_after_the_end_is_empty(api, stack) -> None:
    stack.worker("solo", delay=0)
    run_id = api.submit()
    run = approve(api, run_id)

    assert api.events(run_id, after=run["last_event_seq"]) == []


def test_the_event_stream_rejects_unknown_runs_and_bad_ids(api) -> None:
    assert api.client.get(f"/runs/{uuid4()}/events").status_code == 404
    run_id = api.submit()
    for bad in ("abc", "-1"):
        response = api.client.get(
            f"/runs/{run_id}/events", headers={"Last-Event-ID": bad}
        )
        assert response.status_code == 422


def test_a_second_worker_resumes_after_the_owner_is_killed(api, stack) -> None:
    workers = {name: stack.worker(name, delay=1.5) for name in ("alpha", "beta")}
    time.sleep(1.5)  # both are polling before there is anything to claim
    run_id = api.submit()

    run = api.wait(run_id, in_stage("implementing"))
    owner = run["lease_owner"]
    assert len(of_type(decode(api.events(run_id, limit=2)), "run.claimed")) == 1
    workers[owner].send_signal(signal.SIGKILL)
    workers[owner].wait(timeout=5)
    expires_at = api.run(run_id)["lease_expires_at"]

    run = approve(api, run_id)

    assert run["status"] == "completed"
    assert run["lease_generation"] == 3  # the kill, then the approved delivery
    events = decode(api.events(run_id))
    claims = of_type(events, "run.claimed")
    survivor = next(name for name in workers if name != owner)
    assert [c["data"]["worker_id"] for c in claims][:2] == [owner, survivor]
    assert claims[1]["data"]["resumed"] is True
    assert datetime.fromisoformat(claims[1]["created_at"]) >= datetime.fromisoformat(
        expires_at
    )
    started = [(e["stage"], e["attempt"]) for e in of_type(events, "stage.started")]
    assert started == [
        ("planning", 1),
        ("implementing", 1),
        ("implementing", 2),
        ("checking", 1),
        ("reviewing", 1),
        ("delivering", 1),
    ]
    assert len(of_type(events, "run.completed")) == 1


def test_a_stale_owner_that_wakes_up_cannot_write(api, stack) -> None:
    stale = stack.worker("stale", delay=1.5)
    run_id = api.submit()
    api.wait(run_id, in_stage("implementing"))
    stale.send_signal(signal.SIGSTOP)

    stack.worker("fresh", delay=0.2)
    run = api.wait(run_id, settled)
    before = decode(api.events(run_id, limit=run["last_event_seq"]))
    stale.send_signal(signal.SIGCONT)
    time.sleep(3)

    assert run["status"] == "waiting_for_approval"
    assert api.run(run_id)["last_event_seq"] == len(before)
    assert decode(api.events(run_id, limit=len(before))) == before
    assert api.run(run_id) == run
    assert "its lease is gone" in stack.log("stale") or (
        "another owner has it" in stack.log("stale")
    )


def test_a_worker_asked_to_stop_hands_the_run_back(api, stack) -> None:
    leaving = stack.worker("leaving", delay=1, lease=30)
    run_id = api.submit()
    api.wait(run_id, in_stage("planning"))
    leaving.send_signal(signal.SIGTERM)
    assert leaving.wait(timeout=10) == 0

    run = api.run(run_id)
    assert (run["status"], run["stage"], run["lease_owner"]) == (
        "queued",
        "implementing",
        None,
    )
    stack.worker("next", delay=0)
    assert approve(api, run_id)["status"] == "completed"


def test_a_task_is_validated_at_the_boundary(api) -> None:
    for body in (
        {},
        {"title": "no repository"},
        {"repository": "demo", "title": ""},
        {"repository": "demo", "title": "a\u0000b"},
        {"repository": "demo", "title": "t", "status": "completed"},
        {"repository": "../etc", "title": "t"},
    ):
        assert api.client.post("/tasks", json=body).status_code == 422, body


def test_approvals_are_bound_to_the_request_and_recorded_once(api, stack) -> None:
    stack.worker("solo", delay=0)
    run_id = api.submit()
    api.wait(run_id, settled)
    request = api.run(run_id)["snapshot"]["approval_request"]
    assert "patchrelay-notes" in request["diff"]

    assert api.decide(run_id, head_sha="0" * 40).status_code == 409
    assert api.decide(run_id, request_id=str(uuid4())).status_code == 409
    first = api.decide(run_id)
    body = {k: first.json()[k] for k in ("request_id", "head_sha", "decision")}
    run = api.wait(run_id, finished)
    again = api.client.post(f"/runs/{run_id}/approvals", json=body)
    other = api.client.post(
        f"/runs/{run_id}/approvals", json=body | {"decision": "changes_requested"}
    )

    assert (first.status_code, again.status_code, other.status_code) == (200, 200, 409)
    assert again.json() == first.json()
    assert api.run(run_id) == run
    repository = stack.repository
    assert repository.git("rev-parse", run["snapshot"]["branch"]) == body["head_sha"]
    assert repository.git("rev-parse", "main") == run["snapshot"]["base_sha"]
    assert repository.git("worktree", "list").count("\n") == 0
