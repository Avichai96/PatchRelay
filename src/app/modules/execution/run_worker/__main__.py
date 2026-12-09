"""Run a worker: `uv run python -m app.modules.execution.run_worker`."""

import asyncio
import logging

from app.modules.execution.run_worker.process import WorkerProcess

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    asyncio.run(WorkerProcess().run())
