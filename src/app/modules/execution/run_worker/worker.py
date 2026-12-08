"""Claim a run, keep its lease alive, and advance it one safe step at a time."""

import asyncio
import logging

from app.client.postgres_client import PostgresClient, PostgresClientError
from app.modules.execution.domain.events import Transition
from app.modules.execution.domain.provider import ModelProvider, ProviderError
from app.modules.execution.domain.snapshot import RunSnapshot
from app.modules.execution.domain.types import RunStatus
from app.modules.execution.domain.workflow import InvalidTransitionError, Workflow
from app.modules.execution.run_service.exceptions import (
    RunError,
    RunLeaseLostError,
)
from app.modules.execution.run_service.schema import ClaimedRun, Lease
from app.modules.execution.run_service.service import RunService

from .config import RunWorkerConfig
from .exceptions import RunWorkerError

logger = logging.getLogger(__name__)


class RunWorker:
    """Executes one run at a time with whichever ModelProvider it is given.

    Every write presents the lease, so a worker that lost it changes nothing.
    """

    def __init__(
        self,
        client: PostgresClient,
        provider: ModelProvider,
        config: RunWorkerConfig,
    ) -> None:
        self.client = client
        self.provider = provider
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
        lease, snapshot = claimed.lease, claimed.snapshot
        try:
            while snapshot.status is RunStatus.RUNNING:
                if self.stopping.is_set():
                    release = self.workflow.release(snapshot, worker_id=lease.worker_id)
                    await self._apply(lease, release)
                    return
                snapshot = await self._apply(lease, self.workflow.start_stage(snapshot))
                if snapshot.status is not RunStatus.RUNNING:
                    break
                outcome = await self._run_stage(snapshot)
                snapshot = await self._apply(lease, outcome)
        except RunLeaseLostError:
            logger.warning("Dropped run %s: another owner has it", lease.run_id)
            return
        logger.info("Run %s is %s", lease.run_id, snapshot.status)

    async def _run_stage(self, snapshot: RunSnapshot) -> Transition:
        request = self.workflow.request_for(snapshot)
        try:
            async with asyncio.timeout(self.config.stage_timeout_seconds):
                response = await self.provider.complete(request)
            return self.workflow.finish_stage(
                snapshot, response, provider=self.provider.name
            )
        except TimeoutError:
            logger.warning("Stage %s timed out", request.operation_id)
            return self.workflow.stage_error(snapshot, "stage timed out")
        except (ProviderError, InvalidTransitionError) as error:
            logger.warning("Stage %s failed", request.operation_id, exc_info=True)
            return self.workflow.stage_error(snapshot, str(error))

    async def _apply(self, lease: Lease, transition: Transition) -> RunSnapshot:
        async with self.client.session() as session:
            return await RunService(session).apply(lease, transition)
