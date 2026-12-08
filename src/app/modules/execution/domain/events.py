"""The events a transition produces, before the log gives them a sequence number."""

from pydantic import Field, JsonValue

from .snapshot import FrozenModel, RunSnapshot
from .types import EventType, Stage

EVENT_SCHEMA_VERSION = 1


class NewEvent(FrozenModel):
    """An event waiting to be appended to its run's log."""

    type: EventType
    component: str
    stage: Stage | None = None
    attempt: int = 0
    data: dict[str, JsonValue] = Field(default_factory=dict)


class Transition(FrozenModel):
    """The next snapshot of a run and the events that explain it.

    Persistence writes both in one transaction.
    """

    snapshot: RunSnapshot
    events: tuple[NewEvent, ...]
