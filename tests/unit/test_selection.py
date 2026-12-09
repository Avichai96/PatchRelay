"""Model selection: parsing, effort degradation, layering and old snapshots."""

import json
from uuid import uuid4

import pytest

from app.modules.execution.domain.selection import (
    ModelCatalog,
    ModelInfo,
    ModelPlan,
    ModelSelection,
)
from app.modules.execution.domain.snapshot import RunSnapshot, TaskSpec
from app.modules.execution.domain.types import Effort, RunStatus, Stage
from app.modules.execution.domain.workflow import Workflow

FALLBACK = ModelSelection(provider="fake", model="fake")
CATALOG = ModelCatalog(
    (
        ModelInfo(provider="p", model="small", efforts=(Effort.LOW,)),
        ModelInfo(provider="p", model="big", efforts=(Effort.MEDIUM, Effort.HIGH)),
        ModelInfo(provider="p", model="plain"),
    )
)


@pytest.mark.parametrize(
    ("text", "model", "effort"),
    [
        ("openai:gpt-x", "gpt-x", None),
        ("openai:gpt-x@high", "gpt-x", Effort.HIGH),
        (
            "bedrock:global.anthropic.claude-x-v1:0@low",
            "global.anthropic.claude-x-v1:0",
            Effort.LOW,
        ),
    ],
)
def test_a_selection_is_read_from_text(text, model, effort) -> None:
    selection = ModelSelection.parse(text)
    assert (selection.model, selection.effort) == (model, effort)
    assert ModelSelection.parse(selection.label()) == selection


@pytest.mark.parametrize("text", ["", "openai", "openai:", "openai:m@extreme"])
def test_a_bad_selection_is_refused(text) -> None:
    with pytest.raises(ValueError):
        ModelSelection.parse(text)


@pytest.mark.parametrize(
    ("model", "wanted", "got"),
    [
        ("big", Effort.HIGH, Effort.HIGH),
        ("big", Effort.LOW, Effort.MEDIUM),
        ("small", Effort.HIGH, Effort.LOW),
        ("plain", Effort.HIGH, None),
    ],
)
def test_an_unsupported_effort_degrades_to_the_nearest_and_says_so(
    model, wanted, got
) -> None:
    chosen, note = CATALOG.normalize(
        ModelSelection(provider="p", model=model, effort=wanted)
    )
    assert chosen.effort == got
    assert bool(note) == (wanted != got)


def test_a_model_the_catalog_does_not_know_keeps_its_effort() -> None:
    selection = ModelSelection(provider="p", model="new", effort=Effort.HIGH)
    assert CATALOG.normalize(selection) == (selection, "")


def test_the_task_outranks_the_profile_which_outranks_the_default() -> None:
    task = ModelPlan(
        stages={Stage.REVIEWING: ModelSelection(provider="p", model="big")}
    )
    profile = ModelPlan(
        default=ModelSelection(provider="p", model="small"),
        stages={Stage.REVIEWING: ModelSelection(provider="p", model="plain")},
    )
    plan, notes = CATALOG.pin([task, profile], FALLBACK)
    assert plan.stages[Stage.REVIEWING].model == "big"
    assert plan.stages[Stage.PLANNING].model == "small"
    assert CATALOG.pin([None, None], FALLBACK)[0].stages[Stage.IMPLEMENTING] == FALLBACK
    assert notes == ()


def test_a_snapshot_stored_before_model_selection_still_loads() -> None:
    run_id = uuid4()
    old = Workflow().new_run(run_id, TaskSpec(title="t")).snapshot
    stored = json.loads(old.model_dump_json())
    del stored["models"], stored["requested_models"]
    loaded = RunSnapshot.model_validate(stored)
    assert loaded.models is None
    assert loaded.status is RunStatus.QUEUED


def test_the_advisor_comes_from_the_highest_layer_and_its_effort_degrades() -> None:
    task = ModelPlan(
        advisor=ModelSelection(provider="p", model="small", effort=Effort.HIGH)
    )
    worker = ModelPlan(advisor=ModelSelection(provider="p", model="big"))

    plan, notes = CATALOG.pin((task, None, worker), FALLBACK)

    assert plan.advisor == ModelSelection(
        provider="p", model="small", effort=Effort.LOW
    )
    assert any(note.startswith("advisor:") for note in notes)


def test_no_layer_naming_an_advisor_means_no_advice() -> None:
    plan, _ = CATALOG.pin((None, ModelPlan(), ModelPlan(advisor=None)), FALLBACK)
    assert plan.advisor is None
