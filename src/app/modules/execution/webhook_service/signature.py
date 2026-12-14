"""The HMAC GitHub signs each delivery with."""

import hashlib
import hmac

from app.modules.execution.webhook_service.constants import SIGNATURE_PREFIX


class Signature:
    """Checks X-Hub-Signature-256 against the raw body, never the parsed one."""

    @staticmethod
    def of(secret: str, body: bytes) -> str:
        digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return f"{SIGNATURE_PREFIX}{digest}"

    @staticmethod
    def valid(secret: str, body: bytes, header: str | None) -> bool:
        if not header:
            return False
        return hmac.compare_digest(Signature.of(secret, body), header)
