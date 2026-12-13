"""Response schemas for the provider service."""

from pydantic import BaseModel

from app.modules.execution.domain.types import Effort
from app.modules.execution.provider_service.types import ProviderState


class ModelRead(BaseModel):
    """A model of the bundled catalog and the effort levels it accepts."""

    model: str
    efforts: list[Effort]


class ProviderRead(BaseModel):
    """One provider as this process sees it.

    `sources` names the environment variables and files found, never their content.
    """

    name: str
    state: ProviderState
    sources: list[str]
    models: list[ModelRead]
