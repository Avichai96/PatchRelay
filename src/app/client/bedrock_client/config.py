"""Settings for the Bedrock adapter, from BEDROCK_* environment variables.

Credentials are not settings: boto3 finds them the usual way (environment, shared
config, SSO or an instance role), so no secret passes through this application.
"""

from pydantic import Field

from app.core.settings import EnvSettings


class BedrockConfig(EnvSettings):
    """Where to call Bedrock, and the limits of each call."""

    region: str = Field(default="us-east-1", validation_alias="BEDROCK_REGION")
    # An AWS profile name; None leaves boto3's own lookup in charge.
    profile: str | None = Field(default=None, validation_alias="BEDROCK_PROFILE")
    timeout_seconds: float = Field(
        default=180, gt=0, validation_alias="BEDROCK_TIMEOUT_SECONDS"
    )
    # Always sent: an unset limit reserves the model's maximum against the quota.
    max_output_tokens: int = Field(
        default=16_000, ge=16, validation_alias="BEDROCK_MAX_OUTPUT_TOKENS"
    )
    max_attempts: int = Field(default=5, ge=1, validation_alias="BEDROCK_MAX_ATTEMPTS")
