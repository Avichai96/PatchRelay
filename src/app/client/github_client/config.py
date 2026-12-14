"""Settings for the GitHub client, from GITHUB_* environment variables."""

from pydantic import Field, SecretStr

from app.core.settings import EnvSettings


class GitHubConfig(EnvSettings):
    """Where the API is and the token the local stopgap uses.

    A deployed integration swaps StaticTokenProvider for one that mints a short-lived
    installation token; nothing else reads GITHUB_TOKEN.
    """

    api_url: str = Field(
        default="https://api.github.com", validation_alias="GITHUB_API_URL"
    )
    # Where git pushes to; a test points it at a local directory of bare repositories.
    git_url: str = Field(
        default="https://github.com", validation_alias="GITHUB_GIT_URL"
    )
    token: SecretStr | None = Field(default=None, validation_alias="GITHUB_TOKEN")
    timeout_seconds: float = Field(
        default=30, gt=0, validation_alias="GITHUB_TIMEOUT_SECONDS"
    )
