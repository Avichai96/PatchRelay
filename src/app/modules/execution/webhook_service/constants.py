"""Constants for the webhook service."""

# GitHub caps a delivery at 25 MB; the events this service reads are far smaller.
MAX_BODY_BYTES = 1_000_000
SIGNATURE_PREFIX = "sha256="
EVENT_ISSUES = "issues"
EVENT_PING = "ping"
ACTION_LABELED = "labeled"
REASON_MAX_LENGTH = 255
