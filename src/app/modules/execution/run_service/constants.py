"""Constants for the run service."""

EVENT_BATCH_SIZE = 100
MAX_COMMENT_LENGTH = 4_000
# One user for now; authentication will name the real one.
ACTOR = "owner"
# The largest event sequence a client may resume from; the column is a 32-bit int.
MAX_EVENT_SEQ = 2**31 - 1
