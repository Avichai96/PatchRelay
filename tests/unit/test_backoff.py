"""The wait between a failed stage and its retry."""

import asyncio
import time

import pytest

from app.modules.execution.run_worker.config import RunWorkerConfig
from app.modules.execution.run_worker.worker import RunWorker


def worker(base: float, cap: float) -> RunWorker:
    config = RunWorkerConfig(retry_backoff_seconds=base, retry_backoff_max_seconds=cap)
    return RunWorker(None, None, config)  # type: ignore[arg-type]


async def waited(subject: RunWorker, failed: int) -> float:
    start = time.monotonic()
    await subject._backoff(failed)
    return time.monotonic() - start


@pytest.mark.parametrize(("failed", "expected"), [(1, 0.05), (2, 0.1), (3, 0.2)])
async def test_the_wait_doubles_with_each_failed_attempt(failed, expected) -> None:
    elapsed = await waited(worker(0.05, 10), failed)
    assert expected <= elapsed < expected + 0.1


async def test_the_wait_is_capped() -> None:
    assert await waited(worker(0.05, 0.1), 6) < 0.2


async def test_a_stop_ends_the_wait_at_once() -> None:
    subject = worker(30, 60)
    asyncio.get_running_loop().call_later(0.05, subject.stopping.set)
    assert await waited(subject, 1) < 1
