"""Claim a run, keep its lease alive, and advance it one safe step at a time."""

import asyncio
import contextlib
import logging
from functools import partial

from app.client.docker_client import DockerClientError
from app.client.git_client import GitClientError
from app.client.github_client import GitHubClientError
from app.client.postgres_client import PostgresClient, PostgresClientError
from app.modules.execution.domain.events import NewEvent, Transition
from app.modules.execution.domain.provider import ProviderError
from app.modules.execution.domain.snapshot import RunSnapshot
from app.modules.execution.domain.types import EventType, RunStatus
from app.modules.execution.domain.workflow import InvalidTransitionError, Workflow
from app.modules.execution.run_service.exceptions import (
    RunError,
    RunLeaseLostError,
)
from app.modules.execution.run_service.schema import ClaimedRun, Lease
from app.modules.execution.run_service.service import RunService
from app.modules.execution.run_worker.config import RunWorkerConfig
from app.modules.execution.run_worker.exceptions import RunWorkerError
from app.modules.execution.run_worker.graph import RunGraph
from app.modules.execution.run_worker.stages import StageExecutor, StageHooks

logger = logging.getLogger(__name__)


class RunWorker:
    """Executes one run at a time with whichever StageExecutor it is given.

    Every write presents the lease, so a worker that lost it changes nothing.
    """

    def __init__(
        self,
        client: PostgresClient,
        executor: StageExecutor,
        config: RunWorkerConfig,
    ) -> None:
        self.client = client
        self.executor = executor
        self.config = config
        self.workflow = Workflow()
        # Set it to stop after the current stage and hand the run back.
        self.stopping = asyncio.Event()

    async def run_once(self) -> bool:
        """Work on one run; return False when none was waiting."""
        try:
            claimed = await self._claim()
            if claimed is None:
                return False
            logger.info(
                "Claimed run %s, generation %s",
                claimed.lease.run_id,
                claimed.lease.generation,
            )
            await self._execute_with_heartbeat(claimed)
        except (RunError, PostgresClientError, OSError) as error:
            raise RunWorkerError("the worker could not advance a run") from error
        return True

    async def _claim(self) -> ClaimedRun | None:
        async with self.client.session() as session:
            return await RunService(session).claim(
                self.config.worker_id, self.config.lease_seconds
            )

    async def _execute_with_heartbeat(self, claimed: ClaimedRun) -> None:
        work = asyncio.create_task(self._execute(claimed))
        heartbeat = asyncio.create_task(self._keep_alive(claimed.lease))
        try:
            await asyncio.wait((work, heartbeat), return_when=asyncio.FIRST_COMPLETED)
        finally:
            # The heartbeat returns only when the lease is gone, which stops the work.
            heartbeat.cancel()
            work_was_done = work.done()
            work.cancel()
            await asyncio.gather(work, heartbeat, return_exceptions=True)
        # Surface an unexpected error from either task instead of dropping it.
        if work_was_done:
            work.result()
        if not heartbeat.cancelled():
            heartbeat.result()

    async def _keep_alive(self, lease: Lease) -> None:
        while True:
            await asyncio.sleep(self.config.heartbeat_seconds)
            try:
                async with self.client.session() as session:
                    await RunService(session).renew(lease, self.config.lease_seconds)
            except RunLeaseLostError:
                logger.warning("Stopped run %s: its lease is gone", lease.run_id)
                return
            # A blip is survivable: the next beat retries, and writes stay guarded.
            except (RunError, PostgresClientError, OSError):
                logger.warning(
                    "Could not renew the lease of run %s", lease.run_id, exc_info=True
                )

    async def _execute(self, claimed: ClaimedRun) -> None:
        lease = claimed.lease
        graph = RunGraph(partial(self._advance, lease))
        try:
            snapshot = await graph.run(claimed.snapshot)
        except RunLeaseLostError:
            logger.warning("Dropped run %s: another owner has it", lease.run_id)
            return
        logger.info("Run %s is %s", lease.run_id, snapshot.status)

    async def _advance(self, lease: Lease, snapshot: RunSnapshot) -> RunSnapshot:
        """Take one safe step: release the run, or run one attempt of its stage."""
        if snapshot.attempt and snapshot.in_flight is None:
            # The last attempt failed. A crash leaves in_flight set and waits no time.
            await self._backoff(snapshot.attempt)
        if self.stopping.is_set():
            release = self.workflow.release(snapshot, worker_id=lease.worker_id)
            return await self._apply(lease, release)
        snapshot = await self._apply(lease, self.workflow.start_stage(snapshot))
        if snapshot.status is not RunStatus.RUNNING:
            return snapshot
        return await self._apply(lease, await self._run_stage(lease, snapshot))

    async def _backoff(self, failed_attempts: int) -> None:
        """Wait before a retry, longer after each failure; a stop ends the wait."""
        delay = min(
            self.config.retry_backoff_seconds * 2 ** (failed_attempts - 1),
            self.config.retry_backoff_max_seconds,
        )
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(delay):
                await self.stopping.wait()

    async def _run_stage(self, lease: Lease, snapshot: RunSnapshot) -> Transition:
        hooks = StageHooks(
            confirm_lease=partial(self._renew, lease),
            on_tool=partial(self._record_tool, lease, snapshot),
        )
        try:
            async with asyncio.timeout(self.config.stage_timeout_seconds):
                result = await self.executor.execute(snapshot, hooks)
            return self.workflow.finish_stage(
                snapshot, result, provider=result.provider
            )
        except TimeoutError:
            logger.warning("A stage of run %s timed out", lease.run_id)
            return self.workflow.stage_error(snapshot, "stage timed out")
        except (
            ProviderError,
            GitClientError,
            GitHubClientError,
            DockerClientError,
            InvalidTransitionError,
        ) as error:
            logger.warning("A stage of run %s failed", lease.run_id, exc_info=True)
            return self.workflow.stage_error(snapshot, str(error))

    async def _record_tool(
        self,
        lease: Lease,
        snapshot: RunSnapshot,
        tool: str,
        target: str,
        succeeded: bool,
    ) -> None:
        event = NewEvent(
            type=EventType.TOOL_CALLED,
            component="worker",
            stage=snapshot.stage,
            attempt=snapshot.attempt,
            data={"tool": tool, "target": target[:200], "succeeded": succeeded},
        )
        await self._apply(lease, Transition(snapshot=snapshot, events=(event,)))

    async def _renew(self, lease: Lease) -> None:
        async with self.client.session() as session:
            await RunService(session).renew(lease, self.config.lease_seconds)

    async def _apply(self, lease: Lease, transition: Transition) -> RunSnapshot:
        async with self.client.session() as session:
            return await RunService(session).apply(lease, transition)
