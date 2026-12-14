"""What a delivery's sender is answered, and the parts of an event this reads."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.modules.execution.webhook_service.types import DeliveryOutcome


class WebhookAck(BaseModel):
    """The answer to a delivery: what was decided, and the run if one is working."""

    delivery_id: str
    outcome: DeliveryOutcome
    run_id: UUID | None = None
    reason: str = ""
    # True when this delivery was seen before, so nothing was done again.
    duplicate: bool = False


class _Part(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Label(_Part):
    """A label of an issues event."""

    name: str


class Account(_Part):
    """The GitHub user who caused the event."""

    login: str


class Repo(_Part):
    """The repository of the event."""

    full_name: str


class Installation(_Part):
    """The GitHub App installation that sent the event."""

    id: int


class IssueRefPart(_Part):
    """The issue of the event; a pull request carries this key too."""

    number: int
    pull_request: dict[str, object] | None = None


class IssuesEvent(_Part):
    """The few fields of an `issues` event this service acts on."""

    action: str
    label: Label | None = None
    issue: IssueRefPart
    repository: Repo
    sender: Account
    installation: Installation | None = None
