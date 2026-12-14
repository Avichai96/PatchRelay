"""The app behind the public tunnel serves the webhook route and nothing else."""

import pytest
from fastapi.testclient import TestClient

from app.webhook_main import app


@pytest.fixture
def client() -> TestClient:
    # Not used as a context manager, so the lifespan (and its database) does not start.
    return TestClient(app)


def test_only_the_webhook_route_and_health_exist() -> None:
    paths = set(app.openapi()["paths"])
    assert paths == {"/health", "/webhooks/github"}


@pytest.mark.parametrize(
    ("method", "path"),
    [("POST", "/tasks"), ("GET", "/tasks"), ("POST", "/runs/x/approvals")],
)
def test_the_rest_of_the_api_is_not_reachable(
    client: TestClient, method: str, path: str
) -> None:
    assert client.request(method, path).status_code == 404


def test_health_answers(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_an_unsigned_delivery_is_refused(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "a-test-secret")
    response = client.post("/webhooks/github", content=b"{}")
    assert response.status_code in {400, 401}
