"""Settings for the OpenAI adapter, from OPENAI_* environment variables."""

from pydantic import Field, SecretStr

from app.core.settings import EnvSettings


class OpenAIConfig(EnvSettings):
    """Credentials and limits for the Responses API.

    The key comes from the shell or a deployment, never from a file in git.
    """

    api_key: SecretStr = Field(
        default=SecretStr(""),
        min_length=1,
        validate_default=True,
        validation_alias="OPENAI_API_KEY",
    )
    base_url: str = Field(
        default="https://api.openai.com/v1", validation_alias="OPENAI_BASE_URL"
    )
    timeout_seconds: float = Field(
        default=180, gt=0, validation_alias="OPENAI_TIMEOUT_SECONDS"
    )
    # Tries per request when the API answers with a rate limit or is briefly down.
    max_attempts: int = Field(default=6, ge=1, validation_alias="OPENAI_MAX_ATTEMPTS")
    # A wait longer than this is not spent here; the stage retries after its backoff.
    max_wait_seconds: float = Field(
        default=60, ge=0, validation_alias="OPENAI_MAX_WAIT_SECONDS"
    )
    max_output_tokens: int = Field(
        default=16_000, ge=16, validation_alias="OPENAI_MAX_OUTPUT_TOKENS"
    )
