"""Where each provider's credentials usually come from.

Only names are listed: discovery checks that a variable is set or a file exists, and
never reads a value or a file.
"""

from types import MappingProxyType

HOME_PREFIX = "~"

# Provider name -> (environment variables, files relative to the home directory).
# The fake provider needs no credentials and is not listed.
CREDENTIAL_SOURCES: MappingProxyType[str, tuple[tuple[str, ...], tuple[str, ...]]] = (
    MappingProxyType(
        {
            "openai": (("OPENAI_API_KEY",), ()),
            "bedrock": (
                (
                    "AWS_ACCESS_KEY_ID",
                    "AWS_PROFILE",
                    "AWS_BEARER_TOKEN_BEDROCK",
                    "AWS_WEB_IDENTITY_TOKEN_FILE",
                ),
                (".aws/credentials", ".aws/config"),
            ),
            "anthropic": (("ANTHROPIC_API_KEY",), ()),
            "gemini": (("GEMINI_API_KEY", "GOOGLE_API_KEY"), ()),
        }
    )
)

# Providers that need no credential.
KEYLESS = frozenset({"fake"})
