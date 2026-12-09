"""Fixed values of this package."""

OUTPUT_TAIL_CHARS = 8_000

# docker run's own codes: the container or the command never started.
NOT_STARTED_CODES = frozenset((125, 126, 127))
