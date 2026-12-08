"""Routes for the execution module; fastforge mounts each service router here."""

from fastapi import APIRouter

# fastforge:imports
from .run_service.router import router as run_router
from .task_service.router import router as task_router

# No prefix: the design names the public paths /tasks and /runs.
router = APIRouter()

# fastforge:routers
router.include_router(run_router)
router.include_router(task_router)
