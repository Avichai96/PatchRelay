"""HTTP route for GitHub's webhooks; the signature, not a login, authorises it."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.exceptions import (
    BadGatewayError,
    BadRequestError,
    ServiceUnavailableError,
    UnauthorizedError,
)
from app.modules.execution.task_service.exceptions import (
    IssueUnavailableError,
    TaskUnavailableError,
)
from app.modules.execution.task_service.importer import IssueImporter
from app.modules.execution.webhook_service.exceptions import (
    WebhookDisabledError,
    WebhookPayloadError,
    WebhookSignatureError,
)
from app.modules.execution.webhook_service.schema import WebhookAck
from app.modules.execution.webhook_service.service import WebhookService
from app.modules.execution.webhook_service.types import DeliveryOutcome

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


class DeliveryHeaders(BaseModel):
    """The headers GitHub sends with every delivery."""

    model_config = ConfigDict(extra="ignore")

    delivery: str | None = Field(default=None, alias="x-github-delivery")
    event: str | None = Field(default=None, alias="x-github-event")
    signature: str | None = Field(default=None, alias="x-hub-signature-256")


ServiceDep = Annotated[WebhookService, Depends()]
ImporterDep = Annotated[IssueImporter, Depends(IssueImporter.create)]


@router.post("/github")
async def github(
    request: Request,
    response: Response,
    service: ServiceDep,
    importer: ImporterDep,
    headers: Annotated[DeliveryHeaders, Header()],
) -> WebhookAck:
    """Queue a run when a trusted sender labels an issue; a repeat queues nothing."""
    try:
        ack = await service.receive(
            delivery_id=headers.delivery,
            event=headers.event,
            signature=headers.signature,
            body=await request.body(),
            importer=importer,
        )
    except WebhookDisabledError as error:
        raise ServiceUnavailableError(str(error)) from error
    except WebhookSignatureError as error:
        raise UnauthorizedError(str(error)) from error
    except WebhookPayloadError as error:
        raise BadRequestError(str(error)) from error
    except IssueUnavailableError as error:
        # Nothing is stored, so a redelivery from GitHub's page tries again.
        raise BadGatewayError(str(error)) from error
    except TaskUnavailableError as error:
        raise ServiceUnavailableError(str(error)) from error
    if ack.outcome is DeliveryOutcome.QUEUED and not ack.duplicate:
        response.status_code = status.HTTP_202_ACCEPTED
    return ack
