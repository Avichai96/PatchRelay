"""Fixed values of this package."""

# A repository's hooks would run code from files a model just edited.
SAFE_OPTIONS = (
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "commit.gpgsign=false",
)

NO_COMMIT = "0" * 40

TIMEOUT_SECONDS = 60

# Talking to a remote takes longer than a local command.
PUSH_TIMEOUT_SECONDS = 120
