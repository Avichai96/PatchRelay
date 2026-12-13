"""HTTP routes for the task service; they stay thin and call the service.

Each route turns the service's errors into the HTTP errors in core/exceptions.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response, status

from app.core.exceptions import ConflictError, ServiceUnavailableError
from app.modules.execution.task_service.constants import IDEMPOTENCY_KEY_PATTERN
from app.modules.execution.task_service.exceptions import (
    TaskKeyReusedError,
    TaskUnavailableError,
)
from app.modules.execution.task_service.schema import TaskAccepted, TaskCreate
from app.modules.execution.task_service.service import TaskService

router = APIRouter(prefix="/tasks", tags=["tasks"])

ServiceDep = Annotated[TaskService, Depends()]
IdempotencyKey = Annotated[
    str | None, Header(pattern=IDEMPOTENCY_KEY_PATTERN, alias="Idempotency-Key")
]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_task(
    data: TaskCreate,
    service: ServiceDep,
    response: Response,
    key: IdempotencyKey = None,
) -> TaskAccepted:
    """Queue a task. A repeat with the same Idempotency-Key returns the first answer."""
    try:
        accepted, created = await service.submit(data, key)
    except TaskKeyReusedError as error:
        raise ConflictError(str(error)) from error
    except TaskUnavailableError as error:
        raise ServiceUnavailableError(str(error)) from error
    if not created:
        response.status_code = status.HTTP_200_OK
    return accepted
