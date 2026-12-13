"""Settings for the Anthropic adapter, from ANTHROPIC_* environment variables."""

from pydantic import Field, SecretStr

from app.core.settings import EnvSettings


class AnthropicConfig(EnvSettings):
    """Credentials and limits for the Messages API.

    The key comes from the shell or an ignored env file, never from git.
    """

    api_key: SecretStr = Field(
        default=SecretStr(""),
        min_length=1,
        validate_default=True,
        validation_alias="ANTHROPIC_API_KEY",
    )
    base_url: str | None = Field(default=None, validation_alias="ANTHROPIC_BASE_URL")
    timeout_seconds: float = Field(
        default=180, gt=0, validation_alias="ANTHROPIC_TIMEOUT_SECONDS"
    )
    # Always sent. 16,000 keeps a non-streaming request under the SDK's HTTP timeout.
    max_output_tokens: int = Field(
        default=16_000, ge=16, validation_alias="ANTHROPIC_MAX_OUTPUT_TOKENS"
    )
    # The SDK waits and retries rate limits and brief outages itself.
    max_retries: int = Field(default=5, ge=0, validation_alias="ANTHROPIC_MAX_RETRIES")
