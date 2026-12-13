"""Which credential variables are set, read from the environment.

The values are held as secrets and never exposed: only the names that are set leave
this class.
"""

from pydantic import Field, SecretStr

from app.core.settings import EnvSettings


class ProviderCredentials(EnvSettings):
    """Credential variables of the providers, set or not."""

    openai_api_key: SecretStr | None = Field(
        default=None, validation_alias="OPENAI_API_KEY"
    )
    aws_access_key_id: SecretStr | None = Field(
        default=None, validation_alias="AWS_ACCESS_KEY_ID"
    )
    aws_profile: SecretStr | None = Field(default=None, validation_alias="AWS_PROFILE")
    aws_bearer_token_bedrock: SecretStr | None = Field(
        default=None, validation_alias="AWS_BEARER_TOKEN_BEDROCK"
    )
    aws_web_identity_token_file: SecretStr | None = Field(
        default=None, validation_alias="AWS_WEB_IDENTITY_TOKEN_FILE"
    )
    anthropic_api_key: SecretStr | None = Field(
        default=None, validation_alias="ANTHROPIC_API_KEY"
    )
    gemini_api_key: SecretStr | None = Field(
        default=None, validation_alias="GEMINI_API_KEY"
    )
    google_api_key: SecretStr | None = Field(
        default=None, validation_alias="GOOGLE_API_KEY"
    )

    def present(self) -> frozenset[str]:
        """Names of the variables that are set and not empty."""
        return frozenset(
            str(field.validation_alias)
            for name, field in type(self).model_fields.items()
            if getattr(self, name) is not None
        )
