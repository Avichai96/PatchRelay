"""HTTP routes for the task service; they stay thin and call the service.

Each route turns the service's errors into the HTTP errors in core/exceptions.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.core.exceptions import ServiceUnavailableError
from app.modules.execution.task_service.exceptions import TaskUnavailableError
from app.modules.execution.task_service.schema import TaskAccepted, TaskCreate
from app.modules.execution.task_service.service import TaskService

router = APIRouter(prefix="/tasks", tags=["tasks"])

ServiceDep = Annotated[TaskService, Depends()]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_task(
    data: TaskCreate,
    service: ServiceDep,
) -> TaskAccepted:
    try:
        return await service.submit(data)
    except TaskUnavailableError as error:
        raise ServiceUnavailableError(str(error)) from error
