"""Fixed values of the OpenAI adapter."""

# Error codes that mean the account has no quota or credit left.
# Statuses worth another try: a rate limit, and a gateway that is briefly unavailable.
RETRYABLE_STATUSES = frozenset({429, 502, 503, 504})

# credit_balance_exhausted is the one seen from the real API (HTTP 429).
USAGE_LIMIT_CODES = frozenset(
    {"credit_balance_exhausted", "insufficient_quota", "billing_hard_limit_reached"}
)
