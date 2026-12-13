"""Fixed values of this package."""

from app.modules.execution.domain.types import Effort, Stage

EVENT_SCHEMA_VERSION = 1

# The stages a model plays; checking and delivering run no model.
MODEL_STAGES = (Stage.PLANNING, Stage.IMPLEMENTING, Stage.REVIEWING)

EFFORT_ORDER = tuple(Effort)

STAGES = tuple(Stage)

# The stages that may send the run back to implementing.
REPAIRING_STAGES = frozenset((Stage.CHECKING, Stage.REVIEWING))

# Delivering asks for changes when the approved commit is no longer the head.
CHANGING_STAGES = REPAIRING_STAGES | {Stage.DELIVERING}

# The policies this code can resume; a run of any other policy is not touched.
# Prices are quoted per million tokens.
TOKENS_PER_PRICE_UNIT = 1_000_000

SUPPORTED_POLICY_VERSIONS = frozenset({"m2"})

MAX_DIFF_CHARS = 200_000

TRUNCATED = "\n[diff truncated: inspect the branch before approving]\n"

# owner/name as GitHub allows them: letters, digits, dot, underscore and hyphen.
GITHUB_REPOSITORY_PATTERN = r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$"

# The only shape of issue URL that is imported; no query, fragment or other host.
ISSUE_URL_PATTERN = (
    r"https://github\.com/(?P<owner>[A-Za-z0-9_.-]{1,100})/(?P<name>[A-Za-z0-9_.-]{1,100})"
    r"/issues/(?P<number>[1-9][0-9]{0,9})"
)
