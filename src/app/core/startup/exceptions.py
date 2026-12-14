"""Errors raised while the app starts."""


class SchemaOutOfDateError(RuntimeError):
    """Raised when the database is not at the revision this code expects."""
