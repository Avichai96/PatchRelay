"""Fixed values of the OpenAI adapter."""

# Error codes that mean the account has no quota or credit left.
USAGE_LIMIT_CODES = frozenset({"insufficient_quota", "billing_hard_limit_reached"})
