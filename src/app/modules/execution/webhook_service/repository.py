"""Database access for the webhook service."""

from app.client.postgres_client import PostgresSession
from app.modules.execution.webhook_service.model import WebhookDelivery


class WebhookRepository:
    """Reads and writes delivery rows; it flushes but never commits."""

    def __init__(self, session: PostgresSession) -> None:
        self.session = session

    async def get(self, delivery_id: str) -> WebhookDelivery | None:
        return await self.session.get(WebhookDelivery, delivery_id)

    async def add(self, delivery: WebhookDelivery) -> None:
        self.session.add(delivery)
        await self.session.flush()
