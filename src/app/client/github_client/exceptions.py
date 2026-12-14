"""Errors raised by the GitHub client."""


class GitHubClientError(Exception):
    """Raised when GitHub cannot be reached or does not give a usable answer.

    The message holds a status only, never request or response text.
    """


class GitHubNotFoundError(GitHubClientError):
    """Raised when the repository or issue is missing, or the token cannot see it."""


class GitHubAuthError(GitHubClientError):
    """Raised when GitHub refuses the credentials or the token lacks a permission."""


class GitHubRejectedError(GitHubClientError):
    """Raised when GitHub understood a request and refused it, a 422.

    Opening a draft pull request answers so where drafts are not allowed.
    """
