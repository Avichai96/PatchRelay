"""Run the evals: `uv run local-eval <command>`."""

import sys

from app.modules.evaluation.cli import EvalCli

if __name__ == "__main__":
    sys.exit(EvalCli().main(sys.argv[1:]))
