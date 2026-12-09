"""Transition rules, tested with no database, server or provider."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.modules.execution.domain.provider import Usage
from app.modules.execution.domain.result import StageResult
from app.modules.execution.domain.snapshot import RunSnapshot, TaskSpec, Verdict
from app.modules.execution.domain.types import (
    Decision,
    EventType,
    RunStatus,
    Stage,
    StageOutcome,
)
from app.modules.execution.domain.workflow import InvalidTransitionError, Workflow

workflow = Workflow()
SHA = "a" * 40


def claimed() -> RunSnapshot:
    queued = workflow.new_run(uuid4(), TaskSpec(title="t")).snapshot
    return workflow.claim(queued, worker_id="w", generation=1).snapshot


def run_stage(
    snapshot: RunSnapshot, outcome: StageOutcome = StageOutcome.PASSED, **learned
) -> RunSnapshot:
    started = workflow.start_stage(snapshot).snapshot
    if started.stage is Stage.PLANNING:
        learned = {"branch": "b", "base_sha": SHA, "head_sha": SHA} | learned
    result = StageResult(outcome=outcome, summary="s", **learned)
    return workflow.finish_stage(started, result, provider="fake").snapshot


def waiting() -> RunSnapshot:
    snapshot = claimed()
    while snapshot.status is RunStatus.RUNNING:
        snapshot = run_stage(snapshot)
    return snapshot


def verdict(snapshot: RunSnapshot, decision: Decision, **changes) -> Verdict:
    request = snapshot.approval_request
    assert request is not None
    values = {
        "request_id": request.request_id,
        "head_sha": request.head_sha,
        "decision": decision,
        "actor": "owner",
        "decided_at": datetime.now(UTC),
    }
    return Verdict(**(values | changes))


def test_a_run_waits_for_approval_after_review() -> None:
    snapshot = waiting()
    assert snapshot.status is RunStatus.WAITING_FOR_APPROVAL
    assert snapshot.stage is Stage.DELIVERING
    assert snapshot.approval_request is not None
    assert snapshot.approval_request.head_sha == SHA


def test_an_approved_run_delivers_one_result() -> None:
    snapshot = waiting()
    queued = workflow.decide(snapshot, verdict(snapshot, Decision.APPROVED)).snapshot
    assert queued.status is RunStatus.QUEUED
    delivering = workflow.claim(queued, worker_id="w", generation=2).snapshot
    done = run_stage(delivering)
    assert done.status is RunStatus.COMPLETED
    assert [step.stage for step in done.completed_steps] == list(Stage)


@pytest.mark.parametrize("wrong", [{"head_sha": "b" * 40}, {"request_id": uuid4()}])
def test_a_decision_about_something_else_is_refused(wrong: dict) -> None:
    snapshot = waiting()
    with pytest.raises(InvalidTransitionError):
        workflow.decide(snapshot, verdict(snapshot, Decision.APPROVED, **wrong))


@pytest.mark.parametrize("repairs_left", [0, 1, 2])
def test_requested_changes_go_back_to_implementing_with_the_comment(
    repairs_left: int,
) -> None:
    snapshot = waiting()
    budget = snapshot.budget.model_copy(update={"repairs_remaining": repairs_left})
    snapshot = snapshot.model_copy(update={"budget": budget})
    answer = verdict(snapshot, Decision.CHANGES_REQUESTED, comment="rename it")
    back = workflow.decide(snapshot, answer).snapshot
    assert (back.status, back.stage) == (RunStatus.QUEUED, Stage.IMPLEMENTING)
    assert back.feedback == "rename it"
    assert back.approval_request is None
    assert back.budget.repairs_remaining == 2


def test_a_moved_head_invalidates_the_approval() -> None:
    snapshot = waiting()
    queued = workflow.decide(snapshot, verdict(snapshot, Decision.APPROVED)).snapshot
    delivering = workflow.claim(queued, worker_id="w", generation=2).snapshot
    again = run_stage(delivering, StageOutcome.CHANGES_NEEDED, head_sha="b" * 40)
    assert (again.status, again.stage) == (RunStatus.RUNNING, Stage.CHECKING)
    assert again.head_sha == "b" * 40
    assert again.approval_request is None


def test_a_snapshot_survives_a_json_round_trip() -> None:
    snapshot = waiting()
    assert RunSnapshot.model_validate(snapshot.model_dump(mode="json")) == snapshot


def test_an_interrupted_stage_is_retried_without_redoing_finished_ones() -> None:
    snapshot = run_stage(claimed())
    interrupted = workflow.start_stage(snapshot).snapshot
    resumed = workflow.claim(interrupted, worker_id="other", generation=2)
    assert resumed.events[0].data["resumed"] is True
    again = workflow.start_stage(resumed.snapshot).snapshot
    assert again.stage is Stage.IMPLEMENTING
    assert again.attempt == 2
    assert [step.stage for step in again.completed_steps] == [Stage.PLANNING]


def test_crashing_attempts_spend_the_budget_and_fail_the_run() -> None:
    snapshot = claimed()
    for _ in range(snapshot.budget.max_stage_attempts):
        snapshot = workflow.start_stage(snapshot).snapshot
    failed = workflow.start_stage(snapshot)
    assert failed.snapshot.status is RunStatus.FAILED
    assert [event.type for event in failed.events] == [EventType.RUN_FAILED]


def test_the_repair_loop_is_bounded() -> None:
    snapshot = run_stage(run_stage(claimed()))
    repairs = 0
    while snapshot.status is RunStatus.RUNNING:
        snapshot = run_stage(snapshot, StageOutcome.CHANGES_NEEDED)
        if snapshot.status is RunStatus.RUNNING:
            repairs += 1
            assert snapshot.stage is Stage.IMPLEMENTING
            snapshot = run_stage(snapshot)
    assert repairs == 2
    assert snapshot.status is RunStatus.BLOCKED


def test_the_token_budget_stops_the_run() -> None:
    spent = run_stage(claimed(), usage=Usage(input_tokens=3_000_000))
    assert spent.status is RunStatus.BLOCKED


def test_planning_cannot_ask_for_changes() -> None:
    with pytest.raises(InvalidTransitionError):
        run_stage(claimed(), StageOutcome.CHANGES_NEEDED)


def test_a_waiting_or_finished_run_cannot_be_claimed() -> None:
    blocked = run_stage(claimed(), StageOutcome.BLOCKED)
    for snapshot in (blocked, waiting()):
        with pytest.raises(InvalidTransitionError):
            workflow.claim(snapshot, worker_id="w", generation=2)


def test_a_truncated_diff_says_so() -> None:
    snapshot = run_stage(run_stage(run_stage(claimed())))
    reviewed = run_stage(snapshot, diff="x" * 300_000)
    assert reviewed.approval_request is not None
    assert "diff truncated" in reviewed.approval_request.diff
