"""The vocabulary of the application as a whole."""

from enum import StrEnum


class Environment(StrEnum):
    """Where the app runs; each has its settings and secrets in environment/<value>/."""

    LOCAL = "local"
    DEV = "dev"
    TEST = "test"
    PROD = "prod"
