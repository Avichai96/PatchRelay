"""Constants for the task service."""

TITLE_MAX_LENGTH = 255
DESCRIPTION_MAX_LENGTH = 20_000
CRITERION_MAX_LENGTH = 1_000
MAX_CRITERIA = 20

# PostgreSQL text cannot hold NUL, so it is refused here rather than at the insert.
NO_NUL = r"^[^\x00]*$"
