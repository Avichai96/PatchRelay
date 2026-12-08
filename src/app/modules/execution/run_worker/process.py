"""The worker as an OS process: poll for runs until a signal asks it to stop."""

import asyncio
import contextlib
import logging
import signal

from app.client.fake_provider_client import FakeProviderClient
from app.client.postgres_client import postgres

from .config import RunWorkerConfig
from .exceptions import RunWorkerError
from .worker import RunWorker

logger = logging.getLogger(__name__)


class WorkerProcess:
    """Wires a RunWorker to the shared clients and runs it in a loop.

    This is the one place that picks the provider adapter.
    """

    def __init__(self) -> None:
        self.config = RunWorkerConfig()
        self.worker = RunWorker(postgres, FakeProviderClient(), self.config)

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        for signum in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(signum, self.worker.stopping.set)
        logger.info("Worker %s is waiting for runs", self.config.worker_id)
        try:
            while not self.worker.stopping.is_set():
                if not await self._work():
                    await self._pause()
        finally:
            await postgres.aclose()
        logger.info("Worker %s stopped", self.config.worker_id)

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
