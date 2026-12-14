"""Fixed values of the GitHub client."""

API_VERSION = "2022-11-28"
MEDIA_TYPE = "application/vnd.github+json"
# A body GitHub returns for an issue is data for a model, so it is cut here.
MAX_BODY_CHARS = 20_000

# What an installation token may do: read issues, push, and open pull requests.
APP_PERMISSIONS = {"contents": "write", "pull_requests": "write", "issues": "read"}
# An App's JWT may live ten minutes at most; issued a minute back for clock drift.
JWT_LIFETIME_SECONDS = 540
JWT_BACKDATE_SECONDS = 60
# A cached installation token is replaced this long before it expires.
TOKEN_REFRESH_MARGIN_SECONDS = 300
REPOSITORY_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9._-]+$"
