"""Errors raised by the Postgres client."""


class PostgresClientError(Exception):
    """Base class for every error the Postgres client raises.

    Catch it to handle any client failure in one place.
    """


class PostgresConnectionError(PostgresClientError):
    """Raised when the engine cannot reach PostgreSQL or log in.

    The driver error is chained as __cause__.
    """


class PostgresQueryError(PostgresClientError):
    """Raised when a statement or transaction fails once connected.

    The SQLAlchemy error, with the statement, is chained as __cause__.
    """
