"""Fixed values of the evaluation package."""

from pathlib import Path

# src/app/modules/evaluation/constants.py sits four levels below the project root.
ROOT = Path(__file__).resolve().parents[4]
CASES_DIRECTORY = ROOT / "evals" / "cases"
REPORTS_DIRECTORY = ROOT / "evals" / "reports"
DATABASE = "patchrelay_eval"

# Fixtures are small Python projects that use the standard library's unittest.
CHECK_IMAGE = "python:3.13-slim"
CHECK_ARGV = ("python", "-m", "unittest", "-q")
CHECK_SECONDS = 120
CASE_SECONDS = 1200
# A case is driven at most this many times: worker passes and approvals together.
MAX_PASSES = 8

CONVENTIONAL_COMMIT = (
    r"^(feat|fix|refactor|test|docs|build|chore)(\([a-z0-9_-]+\))?: .+"
)
SUBJECT_MAX_LENGTH = 72
