"""Settings for the GitHub client, from GITHUB_* environment variables."""

from pathlib import Path

from pydantic import Field, SecretStr

from app.core.settings import EnvSettings


class GitHubConfig(EnvSettings):
    """Where the API is, and the token or GitHub App the client acts as.

    With an App id and a key file, the client mints short-lived installation tokens and
    ignores GITHUB_TOKEN. Otherwise it uses GITHUB_TOKEN, the local stopgap.
    """

    api_url: str = Field(
        default="https://api.github.com", validation_alias="GITHUB_API_URL"
    )
    # Where git pushes to; a test points it at a local directory of bare repositories.
    git_url: str = Field(
        default="https://github.com", validation_alias="GITHUB_GIT_URL"
    )
    token: SecretStr | None = Field(default=None, validation_alias="GITHUB_TOKEN")
    # A GitHub App, which replaces the token when both of these are set. The key is a
    # path, so the key itself is never in the environment, a log or an error.
    app_id: str | None = Field(default=None, validation_alias="GITHUB_APP_ID")
    app_private_key_file: Path | None = Field(
        default=None, validation_alias="GITHUB_APP_PRIVATE_KEY_FILE"
    )
    # Which installation to act as; found from the repository when unset.
    app_installation_id: int | None = Field(
        default=None, gt=0, validation_alias="GITHUB_APP_INSTALLATION_ID"
    )

    @property
    def uses_app(self) -> bool:
        """Whether an App is configured, and so GITHUB_TOKEN is not used."""
        return bool(self.app_id and self.app_private_key_file)

    timeout_seconds: float = Field(
        default=30, gt=0, validation_alias="GITHUB_TIMEOUT_SECONDS"
    )
