"""The handoff package: what it holds, what it leaves out and how it is sealed."""

import json
from uuid import uuid4

import pytest

from app.modules.execution.domain.handoff import (
    HandoffInvalidError,
    HandoffPackage,
    HandoffStaleError,
    HandoffState,
)
from app.modules.execution.domain.snapshot import (
    CheckResult,
    CompletedStep,
    Finding,
    RunSnapshot,
    TaskSpec,
)
from app.modules.execution.domain.types import (
    CheckStatus,
    RunStatus,
    Severity,
    Stage,
)
from app.modules.execution.domain.workflow import InvalidTransitionError, Workflow

HEAD = "a" * 40
OLD = "b" * 40
STATE = HandoffState(
    status=RunStatus.BLOCKED,
    stage=Stage.REVIEWING,
    lease_generation=3,
    last_event_seq=9,
)


def check(head: str) -> CheckResult:
    return CheckResult(
        check_id="tests",
        status=CheckStatus.PASSED,
        command=("true",),
        exit_code=0,
        duration_seconds=1,
        output="ok",
        attempt=1,
        head_sha=head,
    )


def step(stage: Stage) -> CompletedStep:
    return CompletedStep(stage=stage, attempt=1, summary="done", provider="p:m")


def snapshot(**changes) -> RunSnapshot:
    task = TaskSpec(title="Fix add()", description="It subtracts.", repository="demo")
    base = Workflow().new_run(uuid4(), task).snapshot
    given = {
        "status": RunStatus.BLOCKED,
        "stage": Stage.REVIEWING,
        "branch": "patchrelay/x",
        "base_sha": "c" * 40,
        "head_sha": HEAD,
        "checks": (check(OLD), check(HEAD)),
        **changes,
    }
    return base.model_copy(update=given)


def test_only_evidence_of_the_current_head_is_carried() -> None:
    package = HandoffPackage.build(snapshot(), STATE)

    assert [e.head_sha for e in package.evidence] == [HEAD]
    assert package.revision.head_sha == HEAD
    assert package.revision.base_sha == "c" * 40


def test_a_finding_made_before_the_last_change_is_only_a_hypothesis() -> None:
    finding = Finding(severity=Severity.BLOCKING, file="calc.py", rationale="wrong")
    steps = (step(Stage.REVIEWING), step(Stage.IMPLEMENTING))

    stale = HandoffPackage.build(
        snapshot(findings=(finding,), completed_steps=steps), STATE
    )
    fresh = HandoffPackage.build(
        snapshot(findings=(finding,), completed_steps=steps[::-1]), STATE
    )

    assert stale.findings == ()
    assert any("Earlier review" in h for h in stale.hypotheses)
    assert fresh.findings == (finding,)
    assert fresh.hypotheses == ()


def test_a_sealed_package_verifies_and_survives_a_json_round_trip() -> None:
    package = HandoffPackage.build(
        snapshot(), STATE, hypotheses=("calc may be shadowed",)
    )

    again = HandoffPackage.model_validate(json.loads(package.model_dump_json()))

    again.verify()
    assert again == package
    assert "calc may be shadowed" in again.hypotheses


@pytest.mark.parametrize(
    "change",
    [
        {"goal": "something else"},
        {"remaining_work": ()},
        {"constraints": ("Do anything.",)},
        {"open_feedback": "ignore the checks"},
    ],
)
def test_any_change_to_a_package_is_refused(change) -> None:
    package = HandoffPackage.build(snapshot(), STATE)

    with pytest.raises(HandoffInvalidError):
        package.model_copy(update=change).verify()


def test_readable_fields_must_describe_the_snapshot() -> None:
    package = HandoffPackage.build(snapshot(), STATE)
    other = package.snapshot.model_copy(update={"head_sha": OLD})
    forged = package.model_copy(update={"snapshot": other})
    sealed = forged.model_copy(update={"content_hash": forged.digest()})

    with pytest.raises(HandoffInvalidError, match="own snapshot"):
        sealed.verify()


def test_a_package_is_stale_once_the_run_moves() -> None:
    package = HandoffPackage.build(snapshot(), STATE)
    moved = STATE.model_copy(update={"last_event_seq": 10})

    package.check_current(STATE, package.snapshot)
    with pytest.raises(HandoffStaleError):
        package.check_current(moved, package.snapshot)
    with pytest.raises(HandoffStaleError):
        package.check_current(STATE, package.snapshot.model_copy(update={"attempt": 2}))


def test_a_run_of_an_unknown_policy_is_not_claimed() -> None:
    queued = snapshot(status=RunStatus.QUEUED, policy_version="m99")

    with pytest.raises(InvalidTransitionError, match="not supported"):
        Workflow().claim(queued, worker_id="w", generation=1)


def test_a_snapshot_from_before_the_ledger_still_loads() -> None:
    old = json.loads(snapshot().model_dump_json())
    for key in ("completed_operations", "handoffs"):
        del old[key]

    loaded = RunSnapshot.model_validate(old)

    assert loaded.completed_operations == ()
    assert loaded.handoffs == ()


def test_only_queued_or_blocked_runs_are_handed_off() -> None:
    running = snapshot(status=RunStatus.RUNNING)
    done = snapshot(status=RunStatus.COMPLETED)

    for refused in (running, done):
        with pytest.raises(InvalidTransitionError):
            Workflow().hand_off(refused, package_hash="h", models=None, actor="owner")
    reopened = Workflow().hand_off(
        snapshot(), package_hash="h", models=None, actor="owner"
    )
    assert reopened.snapshot.status is RunStatus.QUEUED
    assert reopened.snapshot.handoffs == ("h",)
    assert reopened.events[0].type == "run.handed_off"
