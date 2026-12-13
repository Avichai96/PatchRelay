"""What a run's model calls cost, and the ladder a failed check climbs.

The models are scripts that charge a fixed number of tokens per turn.
"""

from decimal import Decimal

from app.modules.execution.domain.provider import ProviderRequest
from app.modules.execution.domain.selection import (
    ModelCatalog,
    ModelInfo,
    ModelPlan,
    ModelSelection,
)
from app.modules.execution.domain.types import Stage
from app.modules.execution.run_service.service import RunService
from app.modules.execution.run_worker.config import RunWorkerConfig
from app.modules.execution.run_worker.profiles import ProfileStore
from app.modules.execution.run_worker.registry import ProviderRegistry
from app.modules.execution.run_worker.stages import StageExecutor
from app.modules.execution.run_worker.worker import RunWorker
from tests.integration.test_code_fix import (
    FIX,
    WRONG,
    CostlySession,
    ScriptedProvider,
    is_advice,
    load,
    submit,
)

ADVISOR = ModelSelection(provider="fake", model="advisor")
CATALOG = ModelCatalog(
    (
        ModelInfo(
            provider="fake",
            model="advisor",
            input_per_million=Decimal(10),
            output_per_million=Decimal(50),
        ),
    )
)
WRONG_AGAIN = {"path": "calc.py", "old_text": "a * b", "new_text": "a / b"}
RIGHT = {"path": "calc.py", "old_text": "a / b", "new_text": "a + b"}


class MeteredProvider(ScriptedProvider):
    """Charges 100 input and 20 output tokens on every turn, advice included."""

    def open(self, request: ProviderRequest):
        return CostlySession(super().open(request))


def worker_for(postgres, repository, provider, catalog=None) -> RunWorker:
    registry = ProviderRegistry({"fake": lambda: provider}, catalog)
    executor = StageExecutor(
        registry, ProfileStore(repository.profiles), repository.worktrees
    )
    return RunWorker(postgres, executor, RunWorkerConfig())


async def usage(postgres, run_id):
    async with postgres.session() as session:
        return await RunService(session).usage(run_id)


async def test_every_call_is_logged_and_priced_where_the_catalog_knows(
    postgres, buggy
) -> None:
    run_id = await submit(postgres, ModelPlan(advisor=ADVISOR))
    provider = MeteredProvider(FIX)

    await worker_for(postgres, buggy, provider, CATALOG).run_once()

    report = await usage(postgres, run_id)
    _, events = await load(postgres, run_id)
    done = [e for e in events if e.type == "stage.completed"]
    # The log of calls adds up to what each stage reported as its usage.
    reported = sum(
        e.data["usage"]["input_tokens"] + e.data["advisor_usage"]["input_tokens"]
        for e in done
    )
    assert report.calls == sum(len(e.data["calls"]) for e in done)
    assert report.calls >= len(provider.requests)
    assert report.input_tokens == reported == 100 * report.calls
    assert report.output_tokens == 20 * report.calls
    advice = next(row for row in report.by_model if row.role == "advisor")
    assert advice.calls == len([r for r in provider.requests if is_advice(r)]) == 1
    # 100 input tokens at 10 and 20 output tokens at 50, per million.
    assert advice.estimated_cost == Decimal("0.002")
    assert report.estimated_cost == Decimal("0.002")
    assert report.unpriced_calls == report.calls - 1
    assert done[0].data["calls"][0]["role"] == "executor"


async def test_a_failed_check_climbs_the_ladder_one_rung_each_repair(
    postgres, buggy
) -> None:
    mid = ModelSelection(provider="fake", model="mid")
    top = ModelSelection(provider="fake", model="top")
    run_id = await submit(postgres, ModelPlan(repair=(mid, top)))
    provider = ScriptedProvider(WRONG, WRONG_AGAIN, RIGHT)

    await worker_for(postgres, buggy, provider).run_once()

    run, _ = await load(postgres, run_id)
    assert run.status == "waiting_for_approval", run.snapshot
    implementing = [
        r.selection.model
        for r in provider.requests
        if r.stage is Stage.IMPLEMENTING and not is_advice(r)
    ]
    assert implementing == ["fake", "mid", "top"]
    assert [m["model"] for m in run.snapshot["models"]["repair"]] == ["mid", "top"]
    # Planning and review keep the stage's own model.
    others = {
        r.selection.model
        for r in provider.requests
        if r.stage is not Stage.IMPLEMENTING
    }
    assert others == {"fake"}
