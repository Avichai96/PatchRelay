"""Build and run the stack in compose.yaml: `uv run local-build`, `uv run local-run`."""

import os
import sys
from pathlib import Path

# compose.yaml sits in the project root, whichever directory `uv run` starts in.
ROOT = Path(__file__).resolve().parents[1]


def build() -> None:
    """Build the images; arguments go on to `docker compose build`, e.g. --no-cache."""
    _compose("build")


def run() -> None:
    """Start the stack; arguments go on to `docker compose up`, e.g. --build or -d."""
    _compose("up")


def _compose(command: str) -> None:
    os.chdir(ROOT)
    # Compose takes over this process, so Ctrl+C reaches it and it stops the stack.
    os.execvp("docker", ["docker", "compose", command, *sys.argv[1:]])
