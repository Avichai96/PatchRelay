"""The vocabulary of a run: its statuses, stages, outcomes and event types."""

from enum import StrEnum


class RunStatus(StrEnum):
    """The state of a run as a whole, stored apart from its current stage.

    waiting_for_input, publishing and cancelled belong to later milestones.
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
    # Runs after approval: confirm the approved head and report the local result.
    DELIVERING = "delivering"


class StageOutcome(StrEnum):
    """What a stage concluded, which decides the next transition."""

    PASSED = "passed"
    CHANGES_NEEDED = "changes_needed"
    BLOCKED = "blocked"


class CheckStatus(StrEnum):
    """How one registered check ended."""

    PASSED = "passed"
    FAILED = "failed"
    # It never gave a verdict: it could not start, or ran out of time.
    BLOCKED = "blocked"


class Severity(StrEnum):
    """Whether a review finding stops the run from reaching approval."""

    BLOCKING = "blocking"
    ADVISORY = "advisory"


class Decision(StrEnum):
    """What the owner answered to an approval request."""

    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"


class EventType(StrEnum):
    """The kinds of entries in a run's event log."""

    RUN_QUEUED = "run.queued"
    RUN_CLAIMED = "run.claimed"
    RUN_RELEASED = "run.released"
    STAGE_STARTED = "stage.started"
    STAGE_COMPLETED = "stage.completed"
    STAGE_ERRORED = "stage.errored"
    TOOL_CALLED = "tool.called"
    APPROVAL_REQUESTED = "approval.requested"
    APPROVAL_GRANTED = "approval.granted"
    APPROVAL_INVALIDATED = "approval.invalidated"
    CHANGES_REQUESTED = "approval.changes_requested"
    RUN_COMPLETED = "run.completed"
    RUN_BLOCKED = "run.blocked"
    RUN_FAILED = "run.failed"
    RUN_HANDED_OFF = "run.handed_off"


class Effort(StrEnum):
    """How much reasoning a model may spend; the members are ordered, lowest first."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class CallRole(StrEnum):
    """Who a model call served: the stage's own model, or its advisor."""

    EXECUTOR = "executor"
    ADVISOR = "advisor"


class OperationKind(StrEnum):
    """The external effects a run's ledger records; each leaves a Git object.

    Every ref is resolved as a Git revision when a run resumes, so a pull request,
    which is not one, is kept out of the ledger.
    """

    BRANCH = "branch"
    COMMIT = "commit"
