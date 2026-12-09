"""Defaults for the Postgres client."""

DEFAULT_HOST = "localhost"
DEFAULT_PORT = 5432
DEFAULT_USER = "postgres"
DEFAULT_DATABASE = "patchrelay"
DEFAULT_POOL_SIZE = 5
DEFAULT_MAX_OVERFLOW = 10
DEFAULT_COMMAND_TIMEOUT_SECONDS = 30.0
# A frozen process must not keep a run's row locked; no transaction here waits long.
DEFAULT_IDLE_TRANSACTION_SECONDS = 10.0
# How much of a word `text <% column` must match; 0.4 lets "jaket" find "jacket".
DEFAULT_FUZZY_THRESHOLD = 0.4
DEFAULT_SEARCH_LIMIT = 10
# Created on connect: pg_trgm backs fuzzy search.
EXTENSIONS = ("pg_trgm",)
