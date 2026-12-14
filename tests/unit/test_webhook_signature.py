"""The HMAC check on a webhook's raw body."""

import pytest

from app.modules.execution.webhook_service.signature import Signature

SECRET = "It's a Secret to Everybody"  # noqa: S105 - GitHub's documented test value
BODY = b"Hello, World!"
# The value GitHub's documentation gives for this secret and payload.
DOCUMENTED = "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17"


def test_it_matches_the_signature_github_documents() -> None:
    assert Signature.of(SECRET, BODY) == DOCUMENTED
    assert Signature.valid(SECRET, BODY, DOCUMENTED)


@pytest.mark.parametrize(
    "header", [None, "", "sha256=", "sha1=abc", DOCUMENTED.upper(), DOCUMENTED[:-1]]
)
def test_anything_else_is_refused(header) -> None:
    assert not Signature.valid(SECRET, BODY, header)


def test_a_changed_body_is_refused() -> None:
    assert not Signature.valid(SECRET, BODY + b" ", DOCUMENTED)
