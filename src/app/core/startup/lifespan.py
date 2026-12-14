"""The app's lifespan, which starts what it needs and closes its clients."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

# fastforge:imports
from app.client.postgres_client import postgres
from app.core.startup.schema import SchemaGuard


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Clients connect on first use; `fastforge add` closes each one here on shutdown.
    # fastforge:startup
    await SchemaGuard.require_current(postgres)

    yield
    # fastforge:shutdown
    await postgres.aclose()
