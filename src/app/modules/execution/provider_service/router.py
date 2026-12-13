"""HTTP route that lists the providers this process could use."""

from pathlib import Path

from fastapi import APIRouter

from app.core.exceptions import ServiceUnavailableError
from app.modules.execution.provider_service.config import ProviderCredentials
from app.modules.execution.provider_service.discovery import ProviderDiscovery
from app.modules.execution.provider_service.schema import ProviderRead
from app.modules.execution.run_worker.catalog import CatalogError, CatalogLoader
from app.modules.execution.run_worker.constants import PROVIDER_FACTORIES

router = APIRouter(prefix="/providers", tags=["providers"])


@router.get("")
async def list_providers() -> list[ProviderRead]:
    try:
        catalog = CatalogLoader().load()
    except CatalogError as error:
        raise ServiceUnavailableError(str(error)) from error
    # The environment is read on each request, so the answer follows it.
    discovery = ProviderDiscovery(
        PROVIDER_FACTORIES.keys(), ProviderCredentials().present(), Path.home()
    )
    return discovery.discover(catalog)
