"""FastAPI entry point; run it with `uv run fastapi dev`."""

from fastapi import FastAPI

# fastforge:imports
from app.core.config import settings
from app.core.startup import add_middlewares, lifespan
from app.core.startup.errors import ErrorHandlers
from app.modules.execution.router import router as execution_router

app = FastAPI(title=settings.app_name, debug=settings.debug, lifespan=lifespan)
add_middlewares(app)


ErrorHandlers.add(app)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


# fastforge:routers
app.include_router(execution_router)
