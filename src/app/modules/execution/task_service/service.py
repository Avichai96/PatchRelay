"""Business logic for the task service."""

from uuid import uuid4

from sqlalchemy.exc import SQLAlchemyError

from app.client.postgres_client import SessionDep
from app.modules.execution.domain.snapshot import TaskSpec
from app.modules.execution.domain.workflow import Workflow
from app.modules.execution.run_service.model import Run
from app.modules.execution.run_service.repository import RunRepository
from app.modules.execution.task_service.exceptions import TaskUnavailableError
from app.modules.execution.task_service.model import Task
from app.modules.execution.task_service.repository import TaskRepository
from app.modules.execution.task_service.schema import TaskAccepted, TaskCreate


class TaskService:
    """Use cases for tasks.

    A submitted task, its queued run and the first event commit together.
    """

    def __init__(self, session: SessionDep) -> None:
        self.session = session
        self.repository = TaskRepository(session)
        # The run repository, not RunService, which would commit on its own.
        self.runs = RunRepository(session)

    async def submit(self, data: TaskCreate) -> TaskAccepted:
        spec = TaskSpec(
            title=data.title,
            description=data.description,
            acceptance_criteria=tuple(data.acceptance_criteria),
            repository=data.repository,
        )
        run_id = uuid4()
        transition = Workflow().new_run(run_id, spec, data.models)
        snapshot = transition.snapshot
        try:
            task = await self.repository.add(Task(**spec.model_dump(mode="json")))
            run = Run(
                id=run_id,
                task_id=task.id,
                status=snapshot.status,
                stage=snapshot.stage,
                snapshot=snapshot.model_dump(mode="json"),
            )
            await self.runs.add(run, transition)
            await self.session.commit()
        except (SQLAlchemyError, OSError) as error:
            raise TaskUnavailableError from error
        return TaskAccepted(task_id=task.id, run_id=run_id, status=snapshot.status)
