"""A model that is out of quota hands its stage to the next one.

The models are scripts, so these prove the machinery and not any model's skill.
"""

from app.modules.execution.domain.provider import ProviderRequest, UsageLimitError
from app.modules.execution.domain.selection import ModelPlan, ModelSelection
from app.modules.execution.run_worker.config import RunWorkerConfig
from app.modules.execution.run_worker.profiles import ProfileStore
from app.modules.execution.run_worker.registry import ProviderRegistry
from app.modules.execution.run_worker.stages import StageExecutor
from app.modules.execution.run_worker.worker import RunWorker
from tests.integration.test_code_fix import FIX, ScriptedProvider, load, submit

ALPHA = ModelSelection(provider="alpha", model="a")
BETA = ModelSelection(provider="beta", model="b")


class OutOfQuota(ScriptedProvider):
    """Refuses every session, as a provider whose credit ran out does."""

    def open(self, request: ProviderRequest):
        self.requests.append(request)
        raise UsageLimitError("the quota is used up")


def worker_for(postgres, repository, alpha, beta) -> RunWorker:
    registry = ProviderRegistry(
        {"alpha": lambda: alpha, "beta": lambda: beta}, default=ALPHA
    )
    executor = StageExecutor(
        registry, ProfileStore(repository.profiles), repository.worktrees
    )
    return RunWorker(postgres, executor, RunWorkerConfig())


async def test_a_stage_moves_to_the_next_model_without_spending_an_attempt(
    postgres, buggy
) -> None:
    run_id = await submit(postgres, ModelPlan(failover=(BETA,)))
    alpha, beta = OutOfQuota(), ScriptedProvider(FIX)

    await worker_for(postgres, buggy, alpha, beta).run_once()

    run, events = await load(postgres, run_id)
    assert run.status == "waiting_for_approval", run.snapshot
    assert "stage.errored" not in [e.type for e in events]
    steps = run.snapshot["completed_steps"]
    assert {s["provider"] for s in steps if s["stage"] != "checking"} == {"beta:b"}
    assert "Usage limit reached on alpha:a; used beta:b" in steps[0]["summary"]
    # Every stage was tried on alpha first, and none spent a second attempt.
    assert {e.attempt for e in events if e.type == "stage.started"} == {1}
    assert len(alpha.requests) >= 3
    assert [m["model"] for m in run.snapshot["models"]["failover"]] == ["b"]


async def test_without_a_spare_the_stage_fails_and_is_retried(postgres, buggy) -> None:
    run_id = await submit(postgres)
    alpha, beta = OutOfQuota(), ScriptedProvider(FIX)

    await worker_for(postgres, buggy, alpha, beta).run_once()

    run, events = await load(postgres, run_id)
    assert run.status == "failed", run.snapshot
    assert [e.type for e in events].count("stage.errored") == 3
    assert beta.requests == []


async def test_when_every_model_is_out_the_last_error_is_a_stage_error(
    postgres, buggy
) -> None:
    run_id = await submit(postgres, ModelPlan(failover=(BETA,)))
    alpha, beta = OutOfQuota(), OutOfQuota()

    await worker_for(postgres, buggy, alpha, beta).run_once()

    run, events = await load(postgres, run_id)
    assert run.status == "failed"
    errors = [e.data["reason"] for e in events if e.type == "stage.errored"]
    assert errors == ["the quota is used up"] * 3
