"""Transition rules, tested with no database, server or provider."""

from uuid import uuid4

import pytest

from app.modules.execution.domain.provider import ProviderResponse
from app.modules.execution.domain.snapshot import RunSnapshot, TaskSpec
from app.modules.execution.domain.types import (
    EventType,
    RunStatus,
    Stage,
    StageOutcome,
)
from app.modules.execution.domain.workflow import InvalidTransitionError, Workflow

workflow = Workflow()


def claimed() -> RunSnapshot:
    queued = workflow.new_run(uuid4(), TaskSpec(title="t")).snapshot
    return workflow.claim(queued, worker_id="w", generation=1).snapshot


def run_stage(snapshot: RunSnapshot, outcome: StageOutcome) -> RunSnapshot:
    started = workflow.start_stage(snapshot).snapshot
    response = ProviderResponse(outcome=outcome, summary="s")
    return workflow.finish_stage(started, response, provider="fake").snapshot


def test_stages_run_in_order_and_end_with_one_result() -> None:
    snapshot = claimed()
    seen = []
    while snapshot.status is RunStatus.RUNNING:
        seen.append(snapshot.stage)
        snapshot = run_stage(snapshot, StageOutcome.PASSED)
    assert seen == list(Stage)
    assert snapshot.status is RunStatus.COMPLETED
    assert snapshot.result is not None
    assert snapshot.pending_stages == ()


def test_a_snapshot_survives_a_json_round_trip() -> None:
    snapshot = run_stage(claimed(), StageOutcome.PASSED)
    assert RunSnapshot.model_validate(snapshot.model_dump(mode="json")) == snapshot


def test_an_interrupted_stage_is_retried_without_redoing_finished_ones() -> None:
    snapshot = run_stage(claimed(), StageOutcome.PASSED)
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
    snapshot = run_stage(run_stage(claimed(), StageOutcome.PASSED), StageOutcome.PASSED)
    repairs = 0
    while snapshot.status is RunStatus.RUNNING:
        snapshot = run_stage(snapshot, StageOutcome.CHANGES_NEEDED)
        if snapshot.status is RunStatus.RUNNING:
            repairs += 1
            assert snapshot.stage is Stage.IMPLEMENTING
            snapshot = run_stage(snapshot, StageOutcome.PASSED)
    assert repairs == 2
    assert snapshot.status is RunStatus.BLOCKED


def test_planning_cannot_ask_for_changes() -> None:
    with pytest.raises(InvalidTransitionError):
        run_stage(claimed(), StageOutcome.CHANGES_NEEDED)


def test_a_finished_run_cannot_be_claimed() -> None:
    blocked = run_stage(claimed(), StageOutcome.BLOCKED)
    with pytest.raises(InvalidTransitionError):
        workflow.claim(blocked, worker_id="w", generation=2)
