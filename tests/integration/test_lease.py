"""Lease and failure rules against a real database, without timing on processes."""

import asyncio

import pytest

from app.client.fake_provider_client import FakeProviderClient, FakeProviderConfig
from app.client.fake_provider_client.client import FakeSession
from app.client.postgres_client import (
    PostgresClient,
    PostgresClientError,
    PostgresConfig,
)
from app.modules.execution.domain.provider import ProviderError, ProviderRequest
from app.modules.execution.run_service.exceptions import RunLeaseLostError
from app.modules.execution.run_service.service import RunService
from app.modules.execution.run_worker.config import RunWorkerConfig
from app.modules.execution.run_worker.profiles import ProfileStore
from app.modules.execution.run_worker.registry import ProviderRegistry
from app.modules.execution.run_worker.stages import StageExecutor
from app.modules.execution.run_worker.worker import RunWorker
from app.modules.execution.task_service.schema import TaskCreate
from app.modules.execution.task_service.service import TaskService


class FlakyProvider(FakeProviderClient):
    """The fake provider, failing its first few calls."""

    def __init__(self, failures: int) -> None:
        super().__init__(FakeProviderConfig(delay_seconds=0))
        self.failures = failures

    def open(self, request: ProviderRequest) -> FakeSession:
        if self.failures:
            self.failures -= 1
            raise ProviderError("boom")
        return super().open(request)


async def submit(postgres):
    async with postgres.session() as session:
        accepted, _ = await TaskService(session).submit(
            TaskCreate(repository="demo", title="t")
        )
    return accepted.run_id


async def claim(postgres, worker_id: str, ttl: float = 30):
    async with postgres.session() as session:
        return await RunService(session).claim(worker_id, ttl)


async def load(postgres, run_id):
    async with postgres.session() as session:
        service = RunService(session)
        return await service.get(run_id), await service.events_after(run_id, 0)


async def test_concurrent_claims_give_one_run_to_one_worker(postgres) -> None:
    await submit(postgres)

    results = await asyncio.gather(*(claim(postgres, f"w{n}") for n in range(8)))

    assert len([result for result in results if result is not None]) == 1


async def test_every_write_of_a_former_owner_is_refused(postgres) -> None:
    run_id = await submit(postgres)
    old = await claim(postgres, "old", ttl=0.2)
    await asyncio.sleep(0.3)

    # Expired is already not ownership, even before anyone else claims.
    async with postgres.session() as session:
        service = RunService(session)
        with pytest.raises(RunLeaseLostError):
            await service.apply(old.lease, service.workflow.start_stage(old.snapshot))

    new = await claim(postgres, "new")
    assert new.lease.generation == old.lease.generation + 1
    _, before = await load(postgres, run_id)
    async with postgres.session() as session:
        service = RunService(session)
        with pytest.raises(RunLeaseLostError):
            await service.apply(old.lease, service.workflow.start_stage(old.snapshot))
        with pytest.raises(RunLeaseLostError):
            await service.renew(old.lease, 30)
    run, after = await load(postgres, run_id)
    assert len(after) == len(before)
    assert run.lease_owner == "new"


@pytest.mark.parametrize(
    ("failures", "status", "errors"),
    [(1, "waiting_for_approval", 1), (3, "failed", 3)],
)
async def test_provider_failures_are_retried_within_the_budget(
    postgres, repository, failures: int, status: str, errors: int
) -> None:
    run_id = await submit(postgres)
    executor = StageExecutor(
        ProviderRegistry({"fake": lambda: FlakyProvider(failures)}),
        ProfileStore(repository.profiles),
        repository.worktrees,
    )
    worker = RunWorker(postgres, executor, RunWorkerConfig())

    assert await worker.run_once()

    run, events = await load(postgres, run_id)
    assert run.status == status
    assert run.lease_owner is None
    assert [e.type for e in events].count("stage.errored") == errors
    assert not await worker.run_once()


async def test_a_worker_frozen_inside_a_write_does_not_keep_the_run(postgres) -> None:
    run_id = await submit(postgres)
    frozen = PostgresClient(
        PostgresConfig(database=postgres.config.database, idle_transaction_seconds=1)
    )
    old = await claim(postgres, "old", ttl=0.5)
    try:
        with pytest.raises(PostgresClientError):
            async with frozen.session() as session:
                # The row is now locked, and nothing commits, as under SIGSTOP.
                await RunService(session).repository.renew(old.lease, 0.5)
                await asyncio.sleep(2)
                taken = await claim(postgres, "new")
                await session.commit()
    finally:
        await frozen.aclose()

    assert taken is not None
    assert taken.lease.run_id == run_id
