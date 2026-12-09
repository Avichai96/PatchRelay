"""Start a check container that sees the task's files and nothing else of the host."""

import asyncio
import contextlib
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from app.modules.execution.domain.profile import CheckSpec
from app.modules.execution.domain.types import CheckStatus

from .exceptions import DockerClientError

OUTPUT_TAIL_CHARS = 8_000
# docker run's own codes: the container or the command never started.
NOT_STARTED_CODES = frozenset((125, 126, 127))

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ContainerResult:
    """How a check container ended."""

    status: CheckStatus
    exit_code: int | None
    duration_seconds: float
    output: str


class DockerClient:
    """Runs checks with a read-only mount, no capabilities and no host environment.

    The Docker socket and host credentials are never passed into the container.
    """

    async def run(self, check: CheckSpec, workspace: Path) -> ContainerResult:
        name = f"patchrelay-check-{uuid4().hex[:12]}"
        command = [
            "docker",
            "run",
            "--rm",
            "--name",
            name,
            "--network",
            "bridge" if check.network else "none",
            "--volume",
            f"{workspace}:/workspace:ro",
            "--workdir",
            "/workspace",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--memory",
            "1g",
            "--pids-limit",
            "256",
            "--tmpfs",
            "/tmp",  # noqa: S108 - a path inside the container
            "--env",
            "HOME=/tmp",
            "--env",
            "PYTHONDONTWRITEBYTECODE=1",
            check.image,
            *check.argv,
        ]
        started = time.monotonic()
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except OSError as error:
            raise DockerClientError("docker could not be started") from error
        try:
            async with asyncio.timeout(check.timeout_seconds):
                output, _ = await process.communicate()
        except TimeoutError:
            logger.warning("Check %s timed out", check.id)
            await self._kill(name, process)
            return ContainerResult(
                CheckStatus.BLOCKED,
                None,
                time.monotonic() - started,
                f"timed out after {check.timeout_seconds} seconds",
            )
        # The lease was lost or the stage timed out: leave no container behind.
        except asyncio.CancelledError:
            await asyncio.shield(self._kill(name, process))
            raise
        code = process.returncode
        status = CheckStatus.PASSED if code == 0 else CheckStatus.FAILED
        if code in NOT_STARTED_CODES:
            status = CheckStatus.BLOCKED
        return ContainerResult(
            status,
            code,
            time.monotonic() - started,
            output.decode(errors="replace")[-OUTPUT_TAIL_CHARS:],
        )

    async def _kill(self, name: str, process: asyncio.subprocess.Process) -> None:
        killer = await asyncio.create_subprocess_exec(
            "docker",
            "kill",
            name,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await killer.wait()
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()
