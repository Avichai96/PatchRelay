"""Business logic for webhook intake."""

import json
import logging
from dataclasses import dataclass
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.client.postgres_client import SessionDep
from app.modules.execution.task_service.exceptions import (
    IssueBusyError,
    IssueRejectedError,
    TaskUnavailableError,
)
from app.modules.execution.task_service.importer import IssueImporter
from app.modules.execution.task_service.schema import IssueImport
from app.modules.execution.task_service.service import TaskService
from app.modules.execution.webhook_service.config import WebhookConfig
from app.modules.execution.webhook_service.constants import (
    ACTION_LABELED,
    EVENT_ISSUES,
    MAX_BODY_BYTES,
    REASON_MAX_LENGTH,
)
from app.modules.execution.webhook_service.exceptions import (
    WebhookDisabledError,
    WebhookPayloadError,
    WebhookSignatureError,
)
from app.modules.execution.webhook_service.model import WebhookDelivery
from app.modules.execution.webhook_service.repository import WebhookRepository
from app.modules.execution.webhook_service.schema import IssuesEvent, WebhookAck
from app.modules.execution.webhook_service.signature import Signature
from app.modules.execution.webhook_service.types import DeliveryOutcome

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Seen:
    """What a delivery says about itself, before anything is decided."""

    delivery_id: str
    event: str
    repository: str | None = None
    issue_number: int | None = None


class WebhookService:
    """Turns a signed delivery into at most one queued run.

    Every verified delivery is stored under GitHub's delivery id, and the run it
    queued commits in the same transaction. A redelivery therefore finds its row
    and repeats the first answer; it never queues again.
    """

    def __init__(self, session: SessionDep) -> None:
        self.session = session
        self.config = WebhookConfig()
        self.deliveries = WebhookRepository(session)

    async def receive(
        self,
        *,
        delivery_id: str | None,
        event: str | None,
        signature: str | None,
        body: bytes,
        importer: IssueImporter,
    ) -> WebhookAck:
        """Verify a delivery and act on it once; return what was decided."""
        secret = self.config.secret
        if secret is None:
            raise WebhookDisabledError
        if not Signature.valid(secret.get_secret_value(), body, signature):
            raise WebhookSignatureError
        if not delivery_id or not event or len(body) > MAX_BODY_BYTES:
            raise WebhookPayloadError("The delivery is incomplete or too large")
        try:
            if earlier := await self.deliveries.get(delivery_id):
                return self._ack(earlier, duplicate=True)
            return await self._decide(delivery_id, event, body, importer)
        except SQLAlchemyError as error:
            raise TaskUnavailableError from error

    async def _decide(
        self, delivery_id: str, event: str, body: bytes, importer: IssueImporter
    ) -> WebhookAck:
        seen = _Seen(delivery_id, event)
        parsed = self._parse(event, body)
        if isinstance(parsed, str):
            return await self._record(seen, DeliveryOutcome.IGNORED, parsed)
        repository, number = parsed.repository.full_name, parsed.issue.number
        seen = _Seen(delivery_id, event, repository, number)
        if (reason := self._unwanted(parsed)) is not None:
            return await self._record(seen, DeliveryOutcome.IGNORED, reason)
        url = f"https://github.com/{repository}/issues/{number}"
        try:
            accepted = await TaskService(self.session).import_issue(
                IssueImport(url=url),
                importer,
                before_commit=lambda run_id: self._add(seen, run_id),
            )
        except IssueRejectedError as error:
            logger.warning("Delivery %s was rejected: %s", delivery_id, error)
            return await self._record(seen, DeliveryOutcome.REJECTED, str(error))
        except IssueBusyError as error:
            logger.warning("Delivery %s met an active run: %s", delivery_id, error)
            return await self._record(
                seen, DeliveryOutcome.BUSY, str(error), error.run_id
            )
        except TaskUnavailableError:
            logger.warning("Delivery %s could not be queued", delivery_id)
            # A concurrent copy of this delivery may have won; if so, repeat its answer.
            if earlier := await self.deliveries.get(delivery_id):
                return self._ack(earlier, duplicate=True)
            raise
        return WebhookAck(
            delivery_id=delivery_id,
            outcome=DeliveryOutcome.QUEUED,
            run_id=accepted.run_id,
        )

    def _parse(self, event: str, body: bytes) -> IssuesEvent | str:
        """Return the issues event, or the reason this delivery is not one."""
        if event != EVENT_ISSUES:
            return f"the {event} event does not start work"
        try:
            return IssuesEvent.model_validate(json.loads(body))
        except (ValueError, ValidationError):
            logger.warning("A %s delivery was not readable as an issues event", event)
            return "the payload is not an issues event this service reads"

    def _unwanted(self, event: IssuesEvent) -> str | None:
        """Return why an issues event starts no work, or None when it does."""
        expected = self.config.installation_id
        if expected is not None and (
            event.installation is None or event.installation.id != expected
        ):
            return "the delivery is not from the configured installation"
        if event.action != ACTION_LABELED or event.label is None:
            return f"the action {event.action} does not start work"
        if event.label.name != self.config.label:
            return "the label is not the trigger"
        if event.issue.pull_request is not None:
            return "a pull request is not an issue"
        actors = self.config.allowed_actors
        if event.sender.login.lower() not in actors:
            return "the sender may not trigger runs"
        return None

    def _add(self, seen: "_Seen", run_id: UUID) -> None:
        self.session.add(self._row(seen, DeliveryOutcome.QUEUED, "", run_id))

    async def _record(
        self,
        seen: "_Seen",
        outcome: DeliveryOutcome,
        reason: str,
        run_id: UUID | None = None,
    ) -> WebhookAck:
        delivery = self._row(seen, outcome, reason, run_id)
        await self.deliveries.add(delivery)
        await self.session.commit()
        return self._ack(delivery)

    @staticmethod
    def _row(
        seen: "_Seen", outcome: DeliveryOutcome, reason: str, run_id: UUID | None
    ) -> WebhookDelivery:
        return WebhookDelivery(
            id=seen.delivery_id,
            event=seen.event,
            repository=seen.repository,
            issue_number=seen.issue_number,
            outcome=outcome,
            reason=reason[:REASON_MAX_LENGTH],
            run_id=run_id,
        )

    @staticmethod
    def _ack(delivery: WebhookDelivery, *, duplicate: bool = False) -> WebhookAck:
        return WebhookAck(
            delivery_id=delivery.id,
            outcome=DeliveryOutcome(delivery.outcome),
            run_id=delivery.run_id,
            reason=delivery.reason,
            duplicate=duplicate,
        )
