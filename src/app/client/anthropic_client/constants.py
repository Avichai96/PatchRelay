"""Fixed values of the Anthropic adapter."""

# Stop reasons that end a turn without a usable answer.
REFUSAL = "refusal"
OUT_OF_TOKENS = "max_tokens"

# The API words an empty balance as a bad request; no error code says so, only text.
# This phrase is from memory of the API's behaviour and is not yet verified.
CREDIT_PHRASE = "credit balance"
