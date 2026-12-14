"""Business logic for the task service."""

import hashlib
import json
from collections.abc import Callable
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.client.postgres_client import SessionDep
from app.modules.execution.domain.snapshot import TaskSpec
from app.modules.execution.domain.source import IssueRef
from app.modules.execution.domain.types import RunStatus
from app.modules.execution.domain.workflow import Workflow
from app.modules.execution.run_service.model import Run
from app.modules.execution.run_service.repository import RunRepository
from app.modules.execution.task_service.exceptions import (
    IssueBusyError,
    TaskError,
    TaskKeyReusedError,
    TaskUnavailableError,
)
from app.modules.execution.task_service.importer import IssueImporter
from app.modules.execution.task_service.model import Task
from app.modules.execution.task_service.repository import TaskRepository
from app.modules.execution.task_service.schema import (
    IssueImport,
    TaskAccepted,
    TaskCreate,
)


class TaskService:
    """Use cases for tasks.

    A submitted task, its queued run and the first event commit together.
    """

    def __init__(self, session: SessionDep) -> None:
        self.session = session
        self.repository = TaskRepository(session)
        # The run repository, not RunService, which would commit on its own.
        self.runs = RunRepository(session)

    async def submit(
        self, data: TaskCreate, key: str | None = None
    ) -> tuple[TaskAccepted, bool]:
        """Queue a task; return it and whether it is new.

        With a key, a repeat of the same request returns the first answer and queues
        nothing, and a different request under the key is refused.
        """
        digest = self._digest(data)
        try:
            if key is not None and (earlier := await self._earlier(key, digest)):
                return earlier, False
            return await self._create(data, key, digest), True
        except IntegrityError as error:
            # Two first requests with one key: the one that lost reads the winner.
            await self.session.rollback()
            if key is None:
                raise TaskUnavailableError from error
            return await self._lost_race(key, digest, error), False
        except (SQLAlchemyError, OSError) as error:
            raise TaskUnavailableError from error

    async def import_issue(
        self,
        data: IssueImport,
        importer: IssueImporter,
        before_commit: Callable[[UUID], None] | None = None,
    ) -> TaskAccepted:
        """Queue a task for a GitHub issue of a registered repository.

        before_commit, given the new run's id, adds rows that must commit with it.
        """
        task, issue = await importer.fetch(data.url)
        task = task.model_copy(update={"models": data.models})
        key = f"{issue.repository}#{issue.number}"
        try:
            if (active := await self.runs.active_for_issue(key)) is not None:
                raise IssueBusyError(active.id)
            return await self._create(task, None, "", issue, before_commit)
        except IntegrityError as error:
            # Another request got in between the check and the insert.
            await self.session.rollback()
            raise await self._busy(key) from error
        except (SQLAlchemyError, OSError) as error:
            raise TaskUnavailableError from error

    async def _busy(self, key: str) -> TaskError:
        try:
            active = await self.runs.active_for_issue(key)
        except (SQLAlchemyError, OSError) as error:
            raise TaskUnavailableError from error
        return TaskUnavailableError() if active is None else IssueBusyError(active.id)

    async def _lost_race(
        self, key: str, digest: str, error: IntegrityError
    ) -> TaskAccepted:
        try:
            earlier = await self._earlier(key, digest)
        except (SQLAlchemyError, OSError) as retry_error:
            raise TaskUnavailableError from retry_error
        if earlier is None:
            raise TaskUnavailableError from error
        return earlier

    async def _earlier(self, key: str, digest: str) -> TaskAccepted | None:
        task = await self.repository.by_key(key)
        if task is None:
            return None
        if task.request_digest != digest:
            raise TaskKeyReusedError
        run = await self.runs.for_task(task.id)
        if run is None:
            raise TaskUnavailableError
        return TaskAccepted(
            task_id=task.id, run_id=run.id, status=RunStatus(run.status)
        )

    async def _create(
        self,
        data: TaskCreate,
        key: str | None,
        digest: str,
        issue: IssueRef | None = None,
        before_commit: Callable[[UUID], None] | None = None,
    ) -> TaskAccepted:
        spec = TaskSpec(
            title=data.title,
            description=data.description,
            acceptance_criteria=tuple(data.acceptance_criteria),
            repository=data.repository,
            source="local" if issue is None else "github",
            issue=issue,
        )
        run_id = uuid4()
        transition = Workflow().new_run(run_id, spec, data.models)
        snapshot = transition.snapshot
        task = await self.repository.add(
            Task(
                **spec.model_dump(mode="json", exclude={"issue"}),
                issue_repository=issue.repository if issue else None,
                issue_number=issue.number if issue else None,
                idempotency_key=key,
                request_digest=digest if key else None,
            )
        )
        run = Run(
            id=run_id,
            task_id=task.id,
            status=snapshot.status,
            stage=snapshot.stage,
            snapshot=snapshot.model_dump(mode="json"),
            issue_key=f"{issue.repository}#{issue.number}" if issue else None,
        )
        await self.runs.add(run, transition)
        if before_commit is not None:
            before_commit(run_id)
        await self.session.commit()
        return TaskAccepted(task_id=task.id, run_id=run_id, status=snapshot.status)

    @staticmethod
    def _digest(data: TaskCreate) -> str:
        body = json.dumps(data.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(body.encode()).hexdigest()
