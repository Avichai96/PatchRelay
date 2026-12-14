"""Routes for the execution module; fastforge mounts each service router here."""

from fastapi import APIRouter

# fastforge:imports
from app.modules.execution.provider_service.router import router as provider_router
from app.modules.execution.run_service.router import router as run_router
from app.modules.execution.task_service.router import router as task_router
from app.modules.execution.webhook_service.router import router as webhook_router

# No prefix: the design names the public paths /tasks and /runs.
router = APIRouter()

# fastforge:routers
router.include_router(provider_router)
router.include_router(run_router)
router.include_router(task_router)
router.include_router(webhook_router)
