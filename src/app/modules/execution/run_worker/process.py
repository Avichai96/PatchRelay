"""The worker as an OS process: poll for runs until a signal asks it to stop."""

import asyncio
import contextlib
import logging
import signal

from app.client.git_client import GitClientError
from app.client.postgres_client import postgres
from app.core.startup.schema import SchemaGuard
from app.modules.execution.agents.skills import SkillCatalog
from app.modules.execution.domain.selection import ModelSelection
from app.modules.execution.run_worker.catalog import CatalogLoader
from app.modules.execution.run_worker.config import RunWorkerConfig
from app.modules.execution.run_worker.constants import PROVIDER_FACTORIES
from app.modules.execution.run_worker.exceptions import RunWorkerError
from app.modules.execution.run_worker.profiles import ProfileError, ProfileStore
from app.modules.execution.run_worker.registry import ProviderRegistry
from app.modules.execution.run_worker.stages import StageExecutor
from app.modules.execution.run_worker.worker import RunWorker

logger = logging.getLogger(__name__)


class WorkerProcess:
    """Wires a RunWorker to the shared clients and runs it in a loop.

    This is the one place that lists the provider adapters.
    """

    def __init__(self) -> None:
        self.config = RunWorkerConfig()
        self.executor = executor = StageExecutor(
            ProviderRegistry(
                PROVIDER_FACTORIES,
                CatalogLoader().load(self.config.models_file),
                ModelSelection.parse(self.config.default_model),
                ModelSelection.parse(self.config.default_advisor)
                if self.config.default_advisor
                else None,
            ),
            ProfileStore(self.config.repositories_file),
            self.config.worktree_root,
            skills=SkillCatalog(self.config.skills_dir),
        )
        self.worker = RunWorker(postgres, executor, self.config)

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        for signum in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(signum, self.worker.stopping.set)
        logger.info(
            "Worker %s waits for runs, default model %s",
            self.config.worker_id,
            self.config.default_model,
        )
        try:
            await SchemaGuard.require_current(postgres)
            await self._sweep()
            while not self.worker.stopping.is_set():
                if not await self._work():
                    await self._pause()
        finally:
            await postgres.aclose()
        logger.info("Worker %s stopped", self.config.worker_id)

    async def _sweep(self) -> None:
        """Clear what a worker that was killed left behind; never stop the start."""
        try:
            removed = await self.executor.sweep(self.config.stage_timeout_seconds * 2)
        except (ProfileError, GitClientError, OSError):
            logger.warning("Could not clean old worktrees", exc_info=True)
            return
        if removed:
            logger.info("Removed %d worktrees of an earlier worker", removed)

    async def _work(self) -> bool:
        try:
            return await self.worker.run_once()
        except RunWorkerError:
            logger.exception("Worker %s will retry", self.config.worker_id)
            return False

    async def _pause(self) -> None:
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(self.config.poll_seconds):
                await self.worker.stopping.wait()
