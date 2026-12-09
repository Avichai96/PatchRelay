"""Database access for the task service."""

from app.client.postgres_client import PostgresSession
from app.modules.execution.task_service.model import Task


class TaskRepository:
    """Writes tasks rows.

    Methods flush but never commit; the service owns the transaction.
    """

    def __init__(self, session: PostgresSession) -> None:
        self.session = session

    async def add(self, task: Task) -> Task:
        self.session.add(task)
        await self.session.flush()
        return task
