"""Follow a run's event log for as long as a client is connected."""

import asyncio
from collections.abc import AsyncIterator

from app.client.postgres_client import PostgresClient, PostgresClientError
from app.modules.execution.domain.types import RunStatus
from app.modules.execution.run_service.constants import EVENT_BATCH_SIZE
from app.modules.execution.run_service.exceptions import RunUnavailableError
from app.modules.execution.run_service.schema import RunEventRead
from app.modules.execution.run_service.service import RunService
from app.modules.execution.run_service.types import RunId


class RunEventFeed:
    """The events of one run after a given seq, in order, until the run ends.

    Each read uses a short session, so a slow client holds no database connection.
    """

    def __init__(
        self,
        client: PostgresClient,
        run_id: RunId,
        *,
        after: int,
        poll_seconds: float,
    ) -> None:
        self.client = client
        self.run_id = run_id
        self.after = after
        self.poll_seconds = poll_seconds

    async def __aiter__(self) -> AsyncIterator[RunEventRead]:
        while True:
            ended, events = await self._read()
            for event in events:
                yield event
                self.after = event.seq
            if len(events) == EVENT_BATCH_SIZE:
                continue
            if ended:
                return
            await asyncio.sleep(self.poll_seconds)

    async def _read(self) -> tuple[bool, list[RunEventRead]]:
        try:
            async with self.client.session() as session:
                service = RunService(session)
                # Status first: once it is terminal, the events query sees them all.
                run = await service.get(self.run_id)
                ended = RunStatus(run.status).is_terminal
                events = await service.events_after(self.run_id, self.after)
                return ended, [RunEventRead.model_validate(event) for event in events]
        except PostgresClientError as error:
            raise RunUnavailableError from error
