"""HTTP routes for the run service; they stay thin and call the service.

Each route turns the service's errors into the HTTP errors in core/exceptions.
"""

import logging
from collections.abc import AsyncIterable
from typing import Annotated

from fastapi import APIRouter, Depends, Header
from fastapi.sse import EventSourceResponse, ServerSentEvent

from app.client.postgres_client import PostgresClientError, postgres
from app.core.exceptions import (
    ConflictError,
    NotFoundError,
    ServiceUnavailableError,
    UnprocessableContentError,
)
from app.modules.execution.domain.handoff import HandoffPackage
from app.modules.execution.run_service.config import RunEventsConfig
from app.modules.execution.run_service.constants import MAX_EVENT_SEQ
from app.modules.execution.run_service.exceptions import (
    RunConflictError,
    RunHandoffError,
    RunNotFoundError,
    RunUnavailableError,
)
from app.modules.execution.run_service.feed import RunEventFeed
from app.modules.execution.run_service.model import Run, RunApproval
from app.modules.execution.run_service.schema import (
    ApprovalCreate,
    ApprovalRead,
    HandoffCreate,
    RunRead,
    UsageRead,
)
from app.modules.execution.run_service.service import RunService
from app.modules.execution.run_service.types import RunId

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/runs", tags=["runs"])

ServiceDep = Annotated[RunService, Depends()]
events_config = RunEventsConfig()


@router.get("/{run_id}", response_model=RunRead)
async def get_run(
    run_id: RunId,
    service: ServiceDep,
) -> Run:
    try:
        return await service.get(run_id)
    except RunNotFoundError as error:
        raise NotFoundError(str(error)) from error
    except RunUnavailableError as error:
        raise ServiceUnavailableError(str(error)) from error


@router.post("/{run_id}/approvals", response_model=ApprovalRead)
async def decide_run(
    run_id: RunId,
    data: ApprovalCreate,
    service: ServiceDep,
) -> RunApproval:
    try:
        return await service.decide(run_id, data)
    except RunNotFoundError as error:
        raise NotFoundError(str(error)) from error
    except RunConflictError as error:
        raise ConflictError(str(error)) from error
    except RunUnavailableError as error:
        raise ServiceUnavailableError(str(error)) from error


@router.get("/{run_id}/usage")
async def get_usage(run_id: RunId, service: ServiceDep) -> UsageRead:
    try:
        return await service.usage(run_id)
    except RunNotFoundError as error:
        raise NotFoundError(str(error)) from error
    except RunUnavailableError as error:
        raise ServiceUnavailableError(str(error)) from error


@router.get("/{run_id}/handoff")
async def export_handoff(run_id: RunId, service: ServiceDep) -> HandoffPackage:
    try:
        return await service.export_handoff(run_id)
    except RunNotFoundError as error:
        raise NotFoundError(str(error)) from error
    except RunHandoffError as error:
        raise UnprocessableContentError(str(error)) from error
    except RunUnavailableError as error:
        raise ServiceUnavailableError(str(error)) from error


@router.post("/{run_id}/handoff", response_model=RunRead)
async def hand_off_run(
    run_id: RunId,
    data: HandoffCreate,
    service: ServiceDep,
) -> Run:
    try:
        return await service.hand_off(run_id, data)
    except RunNotFoundError as error:
        raise NotFoundError(str(error)) from error
    except RunConflictError as error:
        raise ConflictError(str(error)) from error
    except RunHandoffError as error:
        raise UnprocessableContentError(str(error)) from error
    except RunUnavailableError as error:
        raise ServiceUnavailableError(str(error)) from error


class OpenFeed:
    """Dependency that makes a missing run a 404 before the stream starts.

    It opens its own session: SessionDep would stay open as long as the stream.
    """

    async def __call__(
        self,
        run_id: RunId,
        last_event_id: Annotated[int, Header(ge=0, le=MAX_EVENT_SEQ)] = 0,
    ) -> RunEventFeed:
        try:
            async with postgres.session() as session:
                await RunService(session).get(run_id)
        except RunNotFoundError as error:
            raise NotFoundError(str(error)) from error
        except (RunUnavailableError, PostgresClientError) as error:
            raise ServiceUnavailableError("Runs are unavailable") from error
        return RunEventFeed(
            postgres,
            run_id,
            after=last_event_id,
            poll_seconds=events_config.poll_seconds,
        )


@router.get("/{run_id}/events", response_class=EventSourceResponse)
async def stream_run_events(
    feed: Annotated[RunEventFeed, Depends(OpenFeed())],
) -> AsyncIterable[ServerSentEvent]:
    try:
        async for event in feed:
            yield ServerSentEvent(id=str(event.seq), event=event.type, data=event)
    # The headers are gone, so end the stream; the client resumes with Last-Event-ID.
    except RunUnavailableError:
        logger.exception("The event stream of run %s stopped", feed.run_id)
