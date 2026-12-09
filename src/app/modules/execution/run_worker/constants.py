"""Fixed values of this package."""

from pathlib import Path

BUNDLED = Path(__file__).with_name("models.toml")

# Far more steps than the repair budget allows, so only a bug reaches it.
RECURSION_LIMIT = 200

STEP_TRAILER = "PatchRelay-Step"

MAX_CONTEXT_DIFF_CHARS = 100_000
