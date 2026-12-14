"""Build, migrate and run the stack.

The commands are `uv run local-build`, `local-migrate`, `local-run`, `local-worker`
and `local-eval`.
"""

import os
import subprocess
import sys
from pathlib import Path

# compose.yaml sits in the project root, whichever directory `uv run` starts in.
ROOT = Path(__file__).resolve().parents[1]
# What the app reads on the host; the services in compose get the same files.
ENV_FILES = ("environment/local/local.config.env", "environment/local/local.secret.env")
WORKER_MODULE = "app.modules.execution.run_worker"
EVAL_MODULE = ["python", "-m", "app.modules.evaluation"]
EVAL_DATABASE = "patchrelay_eval"


def build() -> None:
    """Build the images; arguments go on to `docker compose build`, e.g. --no-cache."""
    _compose("build")


def run() -> None:
    """Start the stack; arguments go on to `docker compose up`, e.g. --build or -d.

    It builds first, since the migrate service runs the migrations baked into the
    image and an older image fails on a revision the database already has. Compose
    runs that service before the API, so the database is current.
    """
    _compose("up", "--build")


def migrate() -> None:
    """Start PostgreSQL if it is down, then bring its schema to the latest revision.

    Arguments go on to alembic, so `uv run local-migrate` upgrades to head and
    `uv run local-migrate downgrade -1` steps back.
    """
    _upgrade(sys.argv[1:] or ["upgrade", "head"])


def worker() -> None:
    """Migrate the database, then run the run worker on the host until it is stopped."""
    _upgrade(["upgrade", "head"])
    _exec_uv(["python", "-m", WORKER_MODULE, *sys.argv[1:]])


def evaluate() -> None:
    """Run the evals, in their own database so the dev database is never touched.

    `uv run local-eval run --label base --model anthropic:claude-opus-5-5` runs every
    case; `list` and `compare` need no database. Each run needs Docker for the checks.
    """
    os.chdir(ROOT)
    # Set here, so a typo cannot point the runs at the dev data.
    env = {**os.environ, "POSTGRES_DB": EVAL_DATABASE}  # noqa: TID251 - a child's env
    if sys.argv[1:2] == ["run"]:
        subprocess.run(
            ["docker", "compose", "up", "--detach", "--wait", "postgres"], check=True
        )
        for command in ([*EVAL_MODULE, "prepare"], ["alembic", "upgrade", "head"]):
            subprocess.run(_uv(command), check=True, env=env)
    argv = _uv([*EVAL_MODULE, *sys.argv[1:]])
    os.execvpe(argv[0], argv, env)


def _upgrade(alembic_arguments: list[str]) -> None:
    os.chdir(ROOT)
    # --wait returns once the healthcheck passes, so alembic never meets a
    # database that is still starting.
    subprocess.run(
        ["docker", "compose", "up", "--detach", "--wait", "postgres"],
        check=True,
    )
    subprocess.run(_uv(["alembic", *alembic_arguments]), check=True)


def _compose(command: str, *defaults: str) -> None:
    os.chdir(ROOT)
    # A default the caller already gave is not repeated.
    extra = [flag for flag in defaults if flag not in sys.argv[1:]]
    # Compose takes over this process, so Ctrl+C reaches it and it stops the stack.
    os.execvp("docker", ["docker", "compose", command, *extra, *sys.argv[1:]])


def _exec_uv(command: list[str]) -> None:
    os.chdir(ROOT)
    argv = _uv(command)
    os.execvp(argv[0], argv)


def _uv(command: list[str]) -> list[str]:
    files = [argument for path in ENV_FILES for argument in ("--env-file", path)]
    return ["uv", "run", *files, *command]
