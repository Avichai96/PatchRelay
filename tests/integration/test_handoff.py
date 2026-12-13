"""A run handed from one provider to another, and the ways a handoff must fail.

The models are scripts, so these prove the machinery and not any model's skill.
"""

import asyncio
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.modules.execution.domain.handoff import HandoffPackage
from app.modules.execution.domain.provider import ProviderRequest
from app.modules.execution.domain.selection import ModelPlan, ModelSelection
from app.modules.execution.domain.types import Stage
from app.modules.execution.run_service.exceptions import (
    RunConflictError,
    RunHandoffError,
)
from app.modules.execution.run_service.model import Run
from app.modules.execution.run_service.schema import HandoffCreate
from app.modules.execution.run_service.service import RunService
from app.modules.execution.run_worker.config import RunWorkerConfig
from app.modules.execution.run_worker.profiles import ProfileStore
from app.modules.execution.run_worker.registry import ProviderRegistry
from app.modules.execution.run_worker.stages import StageExecutor
from app.modules.execution.run_worker.worker import RunWorker
from tests.integration.test_code_fix import FIX, ScriptedProvider, load, submit

BETA = ModelPlan(default=ModelSelection(provider="beta", model="b", effort=None))


class UnavailableReviewer(ScriptedProvider):
    """Does the work, then cannot review, as when a provider's quota runs out."""

    def script(self, request: ProviderRequest) -> list:
        if request.stage is Stage.REVIEWING:
            self.requests.append(request)
            finish = {"outcome": "blocked", "summary": "usage limit reached"}
            return [("finish", finish)]
        return super().script(request)


def two_providers(postgres, repository, alpha, beta) -> RunWorker:
    registry = ProviderRegistry(
        {"alpha": lambda: alpha, "beta": lambda: beta},
        default=ModelSelection(provider="alpha", model="a"),
    )
    executor = StageExecutor(
        registry, ProfileStore(repository.profiles), repository.worktrees
    )
    return RunWorker(postgres, executor, RunWorkerConfig())


async def blocked_run(postgres, repository):
    """Run alpha until its reviewer gives up; return the run and the providers."""
    alpha = UnavailableReviewer(FIX)
    beta = ScriptedProvider()
    run_id = await submit(postgres)
    worker = two_providers(postgres, repository, alpha, beta)
    await worker.run_once()
    run, _ = await load(postgres, run_id)
    assert run.status == "blocked", run.snapshot
    return run_id, worker, alpha, beta


async def export(postgres, run_id) -> HandoffPackage:
    async with postgres.session() as session:
        return await RunService(session).export_handoff(run_id)


async def hand_off(postgres, run_id, package, models=BETA) -> Run:
    async with postgres.session() as session:
        data = HandoffCreate(package=package, models=models)
        return await RunService(session).hand_off(run_id, data)


async def test_a_blocked_run_continues_with_another_provider(postgres, buggy) -> None:
    run_id, worker, alpha, beta = await blocked_run(postgres, buggy)
    package = await export(postgres, run_id)
    commit = package.snapshot.head_sha

    assert package.revision.head_sha == commit
    assert [op.kind for op in package.completed_operations] == ["branch", "commit"]
    assert [(e.check_id, e.head_sha) for e in package.evidence] == [("tests", commit)]
    assert package.goal.startswith("Fix add()")
    assert package.content_hash == package.digest()

    reopened = await hand_off(postgres, run_id, package)
    assert reopened.status == "queued"
    assert reopened.lease_generation == package.state.lease_generation + 1
    await worker.run_once()

    run, events = await load(postgres, run_id)
    assert run.status == "waiting_for_approval", run.snapshot
    assert alpha.stages() == ["planning", "implementing", "reviewing"]
    assert beta.stages() == ["reviewing"]
    assert "Already done: commit" in beta.requests[0].context
    assert "Verified: check tests passed" in beta.requests[0].context
    assert buggy.git("rev-list", "--count", f"main..{run.snapshot['branch']}") == "1"
    assert run.snapshot["head_sha"] == commit
    steps = [(s["stage"], s["provider"]) for s in run.snapshot["completed_steps"]]
    assert steps[-1] == ("reviewing", "beta:b")
    assert steps[0][1] == steps[1][1] == "alpha:a"
    assert run.snapshot["models"]["stages"]["reviewing"]["provider"] == "beta"
    assert run.snapshot["handoffs"] == [package.content_hash]
    handed = next(e for e in events if e.type == "run.handed_off")
    assert handed.data["from_status"] == "blocked"
    assert handed.data["from_models"] == ["alpha:a"]


async def test_a_package_that_was_changed_is_refused(postgres, buggy) -> None:
    run_id, _, _, _ = await blocked_run(postgres, buggy)
    package = await export(postgres, run_id)
    forged = package.model_copy(update={"goal": "Delete everything"})

    with pytest.raises(RunHandoffError, match="hash"):
        await hand_off(postgres, run_id, forged)

    run, _ = await load(postgres, run_id)
    assert run.status == "blocked"
    assert run.lease_generation == package.state.lease_generation


async def test_a_package_for_another_version_is_refused(postgres, buggy) -> None:
    run_id, _, _, _ = await blocked_run(postgres, buggy)
    package = await export(postgres, run_id)
    body = package.model_dump(mode="json") | {"version": 2}

    with pytest.raises(ValidationError):
        HandoffPackage.model_validate(body)


async def test_a_package_for_another_run_is_refused(postgres, buggy) -> None:
    run_id, _, _, _ = await blocked_run(postgres, buggy)
    package = await export(postgres, run_id)
    other = UUID(int=1)

    with pytest.raises(RunHandoffError, match="another run"):
        async with postgres.session() as session:
            data = HandoffCreate(package=package)
            await RunService(session).hand_off(other, data)


async def test_a_package_cannot_be_used_twice(postgres, buggy) -> None:
    run_id, _, _, _ = await blocked_run(postgres, buggy)
    package = await export(postgres, run_id)
    await hand_off(postgres, run_id, package)

    with pytest.raises(RunConflictError, match="changed"):
        await hand_off(postgres, run_id, package)

    run, _ = await load(postgres, run_id)
    assert run.lease_generation == package.state.lease_generation + 1


async def test_of_two_imports_only_one_wins(postgres, buggy) -> None:
    run_id, _, _, _ = await blocked_run(postgres, buggy)
    package = await export(postgres, run_id)

    outcomes = await asyncio.gather(
        hand_off(postgres, run_id, package),
        hand_off(postgres, run_id, package),
        return_exceptions=True,
    )

    won = [o for o in outcomes if isinstance(o, Run)]
    lost = [o for o in outcomes if isinstance(o, RunConflictError)]
    assert (len(won), len(lost)) == (1, 1)
    run, events = await load(postgres, run_id)
    assert run.lease_generation == package.state.lease_generation + 1
    assert [e.type for e in events].count("run.handed_off") == 1


async def test_a_run_with_a_live_lease_is_not_handed_off(postgres, buggy) -> None:
    run_id = await submit(postgres)
    async with postgres.session() as session:
        claimed = await RunService(session).claim("another-worker", 30)
    assert claimed is not None
    package = await export(postgres, run_id)

    with pytest.raises(RunConflictError, match="cannot move"):
        await hand_off(postgres, run_id, package)

    run, _ = await load(postgres, run_id)
    assert (run.status, run.lease_owner) == ("running", "another-worker")


async def test_a_handoff_without_models_keeps_the_pinned_ones(postgres, buggy) -> None:
    run_id, worker, alpha, beta = await blocked_run(postgres, buggy)
    package = await export(postgres, run_id)

    await hand_off(postgres, run_id, package, models=None)
    await worker.run_once()

    # alpha is still unavailable for review, so the run blocks again on alpha.
    run, _ = await load(postgres, run_id)
    assert run.status == "blocked"
    assert beta.stages() == []
    assert alpha.stages().count("reviewing") == 2
    assert alpha.stages().count("implementing") == 1


UNRELATED = "git commit-tree 4b825dc642cb6eb9a060e54bf8d69288fbee4904 -m unrelated"


@pytest.mark.parametrize(
    ("head", "reason"),
    [
        ("0" * 40, "not in the repository"),
        ("unrelated", "does not descend from the base"),
    ],
)
async def test_a_head_that_cannot_be_trusted_blocks_the_resumed_run(
    postgres, buggy, head, reason
) -> None:
    run_id, worker, _, beta = await blocked_run(postgres, buggy)
    if head == "unrelated":
        head = buggy.git(*UNRELATED.split()[1:])
    async with postgres.session() as session:
        run = await session.get(Run, run_id)
        snapshot = dict(run.snapshot)
        snapshot["head_sha"] = head
        snapshot["completed_operations"] = [
            {**op, "ref": head} if op["kind"] == "commit" else op
            for op in snapshot["completed_operations"]
        ]
        run.snapshot = snapshot
        await session.commit()
    package = await export(postgres, run_id)

    await hand_off(postgres, run_id, package)
    await worker.run_once()

    run, _ = await load(postgres, run_id)
    assert run.status == "blocked"
    assert reason in run.snapshot["completed_steps"][-1]["summary"]
    assert beta.stages() == []


async def test_a_policy_this_code_does_not_know_is_not_resumed(postgres, buggy) -> None:
    run_id, _, _, _ = await blocked_run(postgres, buggy)
    package = await export(postgres, run_id)
    snapshot = package.snapshot.model_copy(update={"policy_version": "m99"})
    sealed = HandoffPackage.build(snapshot, package.state)

    with pytest.raises(RunHandoffError, match="not supported"):
        await hand_off(postgres, run_id, sealed)
