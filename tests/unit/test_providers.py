"""Provider discovery: what is found, what is hidden, and that nothing is called."""

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.execution.domain.selection import ModelCatalog, ModelInfo
from app.modules.execution.domain.types import Effort
from app.modules.execution.provider_service import router as provider_router
from app.modules.execution.provider_service.config import ProviderCredentials
from app.modules.execution.provider_service.constants import CREDENTIAL_SOURCES
from app.modules.execution.provider_service.discovery import ProviderDiscovery
from app.modules.execution.provider_service.types import ProviderState
from app.modules.execution.run_worker.constants import PROVIDER_FACTORIES

CATALOG = ModelCatalog(
    (ModelInfo(provider="bedrock", model="m", efforts=(Effort.LOW, Effort.HIGH)),)
)
INSTALLED = ("fake", "openai", "bedrock")


def states(
    variables: set[str], home: Path, installed: tuple[str, ...] = INSTALLED
) -> dict[str, ProviderState]:
    found = ProviderDiscovery(installed, variables, home).discover(CATALOG)
    return {provider.name: provider.state for provider in found}


def test_a_provider_with_a_key_is_ready_and_one_without_is_not(tmp_path) -> None:
    result = states({"OPENAI_API_KEY"}, tmp_path)
    assert result["openai"] is ProviderState.READY
    assert result["bedrock"] is ProviderState.UNCONFIGURED
    assert result["fake"] is ProviderState.READY


def test_a_key_without_an_adapter_is_reported_as_such(tmp_path) -> None:
    result = states({"ANTHROPIC_API_KEY"}, tmp_path)
    assert result["anthropic"] is ProviderState.NO_ADAPTER
    found = ProviderDiscovery(INSTALLED, {"ANTHROPIC_API_KEY"}, tmp_path)
    anthropic = next(p for p in found.discover(CATALOG) if p.name == "anthropic")
    assert anthropic.sources == ["ANTHROPIC_API_KEY"]


def test_an_empty_variable_does_not_count(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "")
    assert "OPENAI_API_KEY" not in ProviderCredentials().present()


def test_every_credential_source_is_read_by_the_settings() -> None:
    wanted = {n for variables, _ in CREDENTIAL_SOURCES.values() for n in variables}
    read = {
        str(field.validation_alias)
        for field in ProviderCredentials.model_fields.values()
    }
    assert wanted == read


def test_aws_files_in_the_home_directory_count_without_being_read(tmp_path) -> None:
    (tmp_path / ".aws").mkdir()
    # A directory named like the file proves the content is never opened.
    (tmp_path / ".aws" / "credentials").mkdir()
    found = ProviderDiscovery(INSTALLED, set(), tmp_path).discover(CATALOG)
    bedrock = next(p for p in found if p.name == "bedrock")
    assert bedrock.state is ProviderState.READY
    assert bedrock.sources == ["~/.aws/credentials"]
    assert bedrock.models[0].efforts == [Effort.LOW, Effort.HIGH]


def test_the_route_never_returns_a_secret(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-very-secret")
    app = FastAPI()
    app.include_router(provider_router.router)
    response = TestClient(app).get("/providers")
    assert response.status_code == 200
    assert "sk-very-secret" not in response.text
    openai = next(p for p in response.json() if p["name"] == "openai")
    assert openai == {
        "name": "openai",
        "state": "ready",
        "sources": ["OPENAI_API_KEY"],
        "models": [],
    }


def test_the_route_lists_what_the_worker_can_build() -> None:
    app = FastAPI()
    app.include_router(provider_router.router)
    found = {p["name"]: p for p in TestClient(app).get("/providers").json()}
    assert set(PROVIDER_FACTORIES) <= set(found)
    assert found["anthropic"]["state"] == "no_adapter"


@pytest.mark.parametrize("name", ["bedrock", "openai"])
def test_the_bundled_catalog_models_appear_under_their_provider(name) -> None:
    app = FastAPI()
    app.include_router(provider_router.router)
    found = {p["name"]: p for p in TestClient(app).get("/providers").json()}
    assert all(isinstance(m["model"], str) for m in found[name]["models"])
