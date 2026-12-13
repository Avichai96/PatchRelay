"""Cost estimates, the usage report and the repair ladder, without a database."""

from decimal import Decimal
from uuid import uuid4

from app.modules.execution.domain.calls import ModelCall
from app.modules.execution.domain.provider import Usage
from app.modules.execution.domain.selection import (
    ModelCatalog,
    ModelInfo,
    ModelPlan,
    ModelSelection,
)
from app.modules.execution.domain.snapshot import Budget, RunSnapshot, TaskSpec
from app.modules.execution.domain.types import CallRole, Effort, EventType, Stage
from app.modules.execution.domain.workflow import Workflow
from app.modules.execution.run_service.model import RunEvent
from app.modules.execution.run_service.usage import UsageReport
from app.modules.execution.run_worker.stages import StageExecutor

PRICED = ModelSelection(provider="p", model="priced")
FREE = ModelSelection(provider="p", model="unpriced")
CATALOG = ModelCatalog(
    (
        ModelInfo(
            provider="p",
            model="priced",
            efforts=(Effort.LOW,),
            input_per_million=Decimal(3),
            output_per_million=Decimal(15),
        ),
        ModelInfo(provider="p", model="half", input_per_million=Decimal(3)),
    )
)


def event(seq: int, calls: list[ModelCall], kind=EventType.STAGE_COMPLETED) -> RunEvent:
    return RunEvent(
        run_id=uuid4(),
        seq=seq,
        type=kind,
        schema_version=1,
        component="worker",
        data={"calls": [c.model_dump(mode="json") for c in calls]},
    )


def call(selection: ModelSelection, role=CallRole.EXECUTOR, i=0, o=0) -> ModelCall:
    return ModelCall(
        role=role, selection=selection, usage=Usage(input_tokens=i, output_tokens=o)
    ).priced(CATALOG)


def test_a_call_costs_its_tokens_at_the_models_prices() -> None:
    assert call(PRICED, i=1_000_000, o=100_000).cost == Decimal("4.5")


def test_a_model_without_prices_has_no_cost_rather_than_zero() -> None:
    assert call(FREE, i=500).cost is None
    # One price alone cannot give an estimate either.
    assert call(ModelSelection(provider="p", model="half"), i=500).cost is None


def test_the_report_adds_calls_by_role_and_model_and_counts_the_unpriced() -> None:
    events = [
        event(1, [call(PRICED, i=1000, o=100), call(FREE, i=50)]),
        event(2, [call(PRICED, CallRole.ADVISOR, i=2000, o=0)]),
        event(3, [call(PRICED, i=999)], kind=EventType.STAGE_STARTED),
    ]

    report = UsageReport().build(events)

    assert (report.calls, report.input_tokens, report.output_tokens) == (3, 3050, 100)
    assert report.unpriced_calls == 1
    assert report.estimated_cost == Decimal("0.0045") + Decimal("0.006")
    rows = {(r.role, r.model): r for r in report.by_model}
    assert rows["executor", "priced"].calls == 1
    assert rows["advisor", "priced"].estimated_cost == Decimal("0.006")
    assert rows["executor", "unpriced"].estimated_cost is None


def test_a_log_without_calls_reports_nothing_instead_of_failing() -> None:
    old = RunEvent(
        run_id=uuid4(),
        seq=1,
        type=EventType.STAGE_COMPLETED,
        schema_version=1,
        component="worker",
        data={"usage": {}},
    )
    report = UsageReport().build([old])
    assert report.calls == 0
    assert report.estimated_cost is None


def test_the_ladder_is_normalized_and_comes_from_the_highest_layer() -> None:
    high = ModelSelection(provider="p", model="priced", effort=Effort.HIGH)
    plan = ModelPlan(repair=(high, FREE))
    lower = ModelPlan(repair=(FREE,))

    pinned, notes = CATALOG.pin((plan, lower), PRICED)

    assert [s.model for s in pinned.repair] == ["priced", "unpriced"]
    assert pinned.repair[0].effort is Effort.LOW
    assert any("repair" in note for note in notes)
    assert CATALOG.pin((None,), PRICED)[0].repair == ()


def snapshot(repairs_remaining: int, feedback: str) -> RunSnapshot:
    fresh = Workflow().new_run(uuid4(), TaskSpec(title="t")).snapshot
    return fresh.model_copy(
        update={
            "budget": Budget(repairs_remaining=repairs_remaining),
            "feedback": feedback,
        }
    )


def test_each_repair_moves_one_rung_up_and_the_last_rung_repeats() -> None:
    plan = ModelPlan(repair=(PRICED, FREE))
    rung = StageExecutor._rung
    stage = Stage.IMPLEMENTING

    assert rung(snapshot(2, "fix it"), plan, stage) is None
    assert rung(snapshot(1, "fix it"), plan, stage) == PRICED
    assert rung(snapshot(0, "fix it"), plan, stage) == FREE
    assert rung(snapshot(0, "fix it"), ModelPlan(repair=(PRICED,)), stage) == PRICED


def test_only_a_repair_of_the_implementer_climbs() -> None:
    plan = ModelPlan(repair=(PRICED,))
    rung = StageExecutor._rung

    assert rung(snapshot(1, ""), plan, Stage.IMPLEMENTING) is None
    assert rung(snapshot(1, "fix it"), plan, Stage.REVIEWING) is None
    assert rung(snapshot(1, "fix it"), ModelPlan(), Stage.IMPLEMENTING) is None
