"""A real database, API process and worker processes for the acceptance tests.

They use a database of their own, patchrelay_test, which each session recreates.
"""

import asyncio
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import asyncpg
import httpx
import pytest

from app.client.postgres_client import PostgresClient, PostgresConfig
from tests.repos import PASSING_TEST, DemoRepository

ROOT = Path(__file__).resolve().parents[2]
DATABASE = "patchrelay_test"
# Set in the owner's env files; tests give each process the ones it needs.
OWNER_SETTINGS = frozenset(
    {
        "GITHUB_TOKEN",
        "GITHUB_WEBHOOK_SECRET",
        "GITHUB_TRIGGER_ACTORS",
        "GITHUB_TRIGGER_LABEL",
    }
)


class Database:
    """Direct access to the test database."""

    def __init__(self) -> None:
        self.config = PostgresConfig()

    async def execute(self, statement: str, database: str = DATABASE) -> None:
        password = self.config.password
        connection = await asyncpg.connect(
            host=self.config.host,
            port=self.config.port,
            user=self.config.user,
            password=password.get_secret_value() if password else None,
            database=database,
        )
        try:
            await connection.execute(statement)
        finally:
            await connection.close()


class Stack:
    """Starts API and worker processes against the test database, and stops them."""

    def __init__(self, logs: Path, repository: DemoRepository) -> None:
        self.logs = logs
        self.repository = repository
        self.processes: list[subprocess.Popen[bytes]] = []

    def start(
        self, name: str, args: list[str], env: dict[str, str]
    ) -> subprocess.Popen:
        with (self.logs / f"{name}.log").open("wb") as log:
            process = subprocess.Popen(
                [sys.executable, "-m", *args],
                cwd=ROOT,
                env={**self._inherited(), "POSTGRES_DB": DATABASE, **env},
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        self.processes.append(process)
        return process

    @staticmethod
    def _inherited() -> dict[str, str]:
        """Return the environment without the owner's real GitHub settings.

        A test sets the ones it needs, so a real token or webhook secret in the env
        file can neither leak into a process nor change what a test expects.
        """
        return {k: v for k, v in os.environ.items() if k not in OWNER_SETTINGS}

    def worker(
        self,
        name: str,
        *,
        delay: float = 0.3,
        lease: float = 2,
        extra: dict[str, str] | None = None,
    ) -> subprocess.Popen:
        env = {
            "RUN_WORKER_ID": name,
            "RUN_WORKER_LEASE_SECONDS": str(lease),
            "RUN_WORKER_HEARTBEAT_SECONDS": str(lease / 5),
            "RUN_WORKER_POLL_SECONDS": "0.1",
            "FAKE_PROVIDER_DELAY_SECONDS": str(delay),
            "RUN_WORKER_DEFAULT_MODEL": "fake:fake",
            "RUN_WORKER_REPOSITORIES_FILE": str(self.repository.profiles),
            "RUN_WORKER_WORKTREE_ROOT": str(self.repository.worktrees),
            **(extra or {}),
        }
        return self.start(name, ["app.modules.execution.run_worker"], env)

    def api(self, extra: dict[str, str] | None = None) -> str:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.start(
            "api",
            ["uvicorn", "app.main:app", "--port", str(port)],
            {
                "RUN_EVENTS_POLL_SECONDS": "0.1",
                "RUN_WORKER_REPOSITORIES_FILE": str(self.repository.profiles),
                **(extra or {}),
            },
        )
        url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                httpx.get(f"{url}/health", timeout=1).raise_for_status()
            except httpx.HTTPError:
                time.sleep(0.1)
            else:
                return url
        raise RuntimeError("the API did not start; see api.log")

    def log(self, name: str) -> str:
        return (self.logs / f"{name}.log").read_text()

    def stop(self) -> None:
        for process in self.processes:
            if process.poll() is None:
                # A process a test froze with SIGSTOP must wake up to exit.
                process.send_signal(signal.SIGCONT)
                process.kill()
            process.wait(timeout=10)


class Api:
    """The calls a client makes, plus waiting for a run to reach a state."""

    def __init__(self, url: str) -> None:
        self.client = httpx.Client(base_url=url, timeout=10)

    def submit(self, title: str = "Fix the bug") -> str:
        body = {"repository": "demo", "title": title}
        response = self.client.post("/tasks", json=body)
        assert response.status_code == 201, response.text
        return response.json()["run_id"]

    def run(self, run_id: str) -> dict[str, Any]:
        response = self.client.get(f"/runs/{run_id}")
        assert response.status_code == 200, response.text
        return response.json()

    def decide(
        self, run_id: str, decision: str = "approved", **changes: str
    ) -> httpx.Response:
        """Answer the run's open approval request."""
        request = self.run(run_id)["snapshot"]["approval_request"]
        body = {
            "request_id": request["request_id"],
            "head_sha": request["head_sha"],
            "decision": decision,
        }
        return self.client.post(f"/runs/{run_id}/approvals", json=body | changes)

    def wait(self, run_id: str, ready, timeout: float = 30) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            run = self.run(run_id)
            if ready(run):
                return run
            time.sleep(0.05)
        raise AssertionError(f"run never got there: {run}")

    def events(
        self, run_id: str, *, after: int = 0, limit: int | None = None
    ) -> list[dict[str, Any]]:
        """Read the SSE stream, disconnecting after limit events if one is given."""
        events: list[dict[str, Any]] = []
        headers = {"Last-Event-ID": str(after)} if after else {}
        url = f"/runs/{run_id}/events"
        with self.client.stream("GET", url, headers=headers) as response:
            assert response.status_code == 200
            fields: dict[str, str] = {}
            for line in response.iter_lines():
                if line.startswith(":"):
                    continue
                if line:
                    key, _, value = line.partition(": ")
                    fields[key] = value
                    continue
                if "id" in fields:
                    events.append({**fields, "id": int(fields["id"])})
                fields = {}
                if len(events) == limit:
                    break
        return events


@pytest.fixture(autouse=True)
def quick_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    """Retry at once; the wait itself is tested apart."""
    monkeypatch.setenv("RUN_WORKER_RETRY_BACKOFF_SECONDS", "0")


@pytest.fixture(scope="session")
def migrated() -> Database:
    database = Database()
    recreate = [
        f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)",
        f"CREATE DATABASE {DATABASE}",
    ]
    for statement in recreate:
        asyncio.run(database.execute(statement, database="postgres"))
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT,
        env={**os.environ, "POSTGRES_DB": DATABASE},
        check=True,
    )
    return database


@pytest.fixture
def database(migrated: Database) -> Database:
    asyncio.run(
        migrated.execute(
            "TRUNCATE tasks, runs, run_events, approvals, webhook_deliveries"
        )
    )
    return migrated


@pytest.fixture
def repository(tmp_path: Path) -> DemoRepository:
    # The fake provider fixes nothing, so the checks must pass as they are.
    return DemoRepository(tmp_path, test=PASSING_TEST)


@pytest.fixture
def stack(
    database: Database, tmp_path: Path, repository: DemoRepository
) -> Iterator[Stack]:
    stack = Stack(tmp_path, repository)
    yield stack
    stack.stop()


@pytest.fixture
def api(stack: Stack) -> Iterator[Api]:
    api = Api(stack.api())
    yield api
    api.client.close()


@pytest.fixture
async def postgres(database: Database) -> AsyncIterator[PostgresClient]:
    client = PostgresClient(PostgresConfig(database=DATABASE))
    yield client
    await client.aclose()


@pytest.fixture
def buggy(tmp_path_factory: pytest.TempPathFactory) -> DemoRepository:
    """Build a repository whose bug a scripted provider fixes."""
    return DemoRepository(tmp_path_factory.mktemp("buggy"))
