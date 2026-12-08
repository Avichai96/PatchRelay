"""The vocabulary of a run: its statuses, stages, outcomes and event types."""

from enum import StrEnum


class RunStatus(StrEnum):
    """The state of a run as a whole, stored apart from its current stage.

    M1 reaches queued, running, completed, blocked and failed.
    """

    QUEUED = "queued"
    RUNNING = "running"
    WAITING_FOR_INPUT = "waiting_for_input"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    PUBLISHING = "publishing"
    COMPLETED = "completed"
    BLOCKED = "blocked"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self in {self.COMPLETED, self.BLOCKED, self.FAILED, self.CANCELLED}


class Stage(StrEnum):
    """One step of the workflow; the members are declared in execution order."""

    PLANNING = "planning"
    IMPLEMENTING = "implementing"
    CHECKING = "checking"
    REVIEWING = "reviewing"


class StageOutcome(StrEnum):
    """What a stage concluded, which decides the next transition."""

    PASSED = "passed"
    CHANGES_NEEDED = "changes_needed"
    BLOCKED = "blocked"


class EventType(StrEnum):
    """The kinds of entries in a run's event log."""

    RUN_QUEUED = "run.queued"
    RUN_CLAIMED = "run.claimed"
    RUN_RELEASED = "run.released"
    STAGE_STARTED = "stage.started"
    STAGE_COMPLETED = "stage.completed"
    STAGE_ERRORED = "stage.errored"
    RUN_COMPLETED = "run.completed"
    RUN_BLOCKED = "run.blocked"
    RUN_FAILED = "run.failed"
