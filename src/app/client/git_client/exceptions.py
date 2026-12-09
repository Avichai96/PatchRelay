"""Errors raised by the git client."""


class GitClientError(Exception):
    """Raised when a git command fails or takes too long.

    The message names the subcommand and git's last line, never file contents.
    """
