"""Settings for webhook intake, from GITHUB_* environment variables."""

from pydantic import Field, SecretStr

from app.core.settings import EnvSettings


class WebhookConfig(EnvSettings):
    """The shared secret, the label that starts a run and who may apply it.

    Without a secret every delivery is refused. Without actors none may trigger a
    run, so turning webhooks on never lets just anyone with access queue work.
    """

    secret: SecretStr | None = Field(
        default=None, validation_alias="GITHUB_WEBHOOK_SECRET"
    )
    label: str = Field(
        default="patchrelay:run", min_length=1, validation_alias="GITHUB_TRIGGER_LABEL"
    )
    # The App installation that may send deliveries. When set, a delivery from any
    # other installation, or from none, starts nothing.
    installation_id: int | None = Field(
        default=None, gt=0, validation_alias="GITHUB_APP_INSTALLATION_ID"
    )
    # Comma-separated GitHub logins.
    actors: str = Field(default="", validation_alias="GITHUB_TRIGGER_ACTORS")

    @property
    def allowed_actors(self) -> frozenset[str]:
        """The logins allowed to trigger a run, lower case."""
        return frozenset(
            name.strip().lower() for name in self.actors.split(",") if name.strip()
        )
