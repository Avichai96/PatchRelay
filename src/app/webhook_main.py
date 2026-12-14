"""The one route GitHub may reach: `uv run local-webhook`.

The main app has no login, so a public URL must never point at it. This app serves
only the signed webhook route and a health check, so a tunnel can safely point here.
"""

from fastapi import FastAPI

from app.core.config import settings
from app.core.startup import lifespan
from app.core.startup.errors import ErrorHandlers
from app.modules.execution.webhook_service.router import router as webhook_router

app = FastAPI(title=f"{settings.app_name} webhooks", lifespan=lifespan)
ErrorHandlers.add(app)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(webhook_router)
