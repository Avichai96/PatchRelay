"""Fixed values of the Bedrock adapter."""

# Error codes that mean the account's quota is used up, not that a call may be retried.
# Throttling is not here: boto3 retries it, and it passes as capacity returns.
USAGE_LIMIT_CODES = frozenset({"ServiceQuotaExceededException"})
