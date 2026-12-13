"""A retried POST /tasks must not queue the work twice."""

from concurrent.futures import ThreadPoolExecutor

import pytest

BODY = {"repository": "demo", "title": "Fix add()"}


def post(api, body=BODY, key: str | None = "key-1"):
    headers = {"Idempotency-Key": key} if key is not None else {}
    return api.client.post("/tasks", json=body, headers=headers)


def test_a_repeated_request_returns_the_first_answer(api) -> None:
    first = post(api)
    again = post(api)

    assert first.status_code == 201
    assert again.status_code == 200
    assert again.json() == first.json()
    run = api.run(first.json()["run_id"])
    # One queued run, with the one event that queuing it wrote.
    assert run["last_event_seq"] == 1


def test_a_different_request_under_the_same_key_is_refused(api) -> None:
    first = post(api)
    other = post(api, {**BODY, "title": "Something else"})

    assert other.status_code == 409
    assert "different request" in other.json()["detail"]
    assert api.run(first.json()["run_id"])["status"] == "queued"


def test_requests_without_a_key_each_queue_a_run(api) -> None:
    first, second = post(api, key=None), post(api, key=None)

    assert (first.status_code, second.status_code) == (201, 201)
    assert first.json()["run_id"] != second.json()["run_id"]


def test_different_keys_queue_different_runs(api) -> None:
    runs = {post(api, key=key).json()["run_id"] for key in ("a", "b")}
    assert len(runs) == 2


@pytest.mark.parametrize("key", ["has space", "x" * 256, "tab\there"])
def test_a_malformed_key_is_refused(api, key) -> None:
    assert post(api, key=key).status_code == 422


def test_simultaneous_requests_with_one_key_queue_one_run(api) -> None:
    with ThreadPoolExecutor(max_workers=8) as pool:
        answers = list(pool.map(lambda _: post(api, key="race"), range(8)))

    assert sorted(a.status_code for a in answers) == [200] * 7 + [201]
    assert len({a.json()["run_id"] for a in answers}) == 1
