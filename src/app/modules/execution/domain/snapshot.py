"""RunSnapshot v1: everything needed to resume a run from its last safe boundary."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.modules.execution.domain.base import FrozenModel
from app.modules.execution.domain.selection import ModelPlan
from app.modules.execution.domain.source import IssueRef
from app.modules.execution.domain.types import (
    CheckStatus,
    Decision,
    OperationKind,
    RunStatus,
    Severity,
    Stage,
)


class TaskSpec(FrozenModel):
    """The task a run works on; its text is data, never instructions to the app."""

    title: str
    description: str = ""
    acceptance_criteria: tuple[str, ...] = ()
    source: Literal["local", "github"] = "local"
    # The issue a github task was imported from; its text is in the fields above.
    issue: IssueRef | None = None
    # The name of a repository profile; runs queued before M2 have none.
    repository: str | None = None


class Budget(FrozenModel):
    """What the run may still spend before it stops."""

    max_stage_attempts: int = Field(default=3, ge=1)
    repairs_remaining: int = Field(default=2, ge=0)
    tokens_remaining: int = 2_000_000
    # Advice is budgeted apart, so it can be capped without stopping the run.
    advisor_tokens_remaining: int = 200_000


class CompletedStep(FrozenModel):
    """A stage that finished, kept in order, repeats included."""

    stage: Stage
    attempt: int
    summary: str
    provider: str


class Operation(FrozenModel):
    """A provider call that started and has no recorded result yet."""

    operation_id: str
    stage: Stage
    attempt: int


class CompletedOperation(FrozenModel):
    """An external action that finished, and the Git object it left.

    A resumed run reads this ledger instead of repeating the action.
    """

    operation_id: str
    stage: Stage
    kind: OperationKind
    ref: str


class CheckResult(FrozenModel):
    """The evidence one check left about one commit."""

    check_id: str
    status: CheckStatus
    command: tuple[str, ...]
    exit_code: int | None
    duration_seconds: float
    # The end of the combined output, bounded so the snapshot stays small.
    output: str
    attempt: int
    head_sha: str


class Finding(FrozenModel):
    """One structured remark of the reviewer."""

    severity: Severity
    file: str
    line: int | None = None
    rationale: str
    action: str = ""


class ApprovalRequest(FrozenModel):
    """What the owner is asked to approve: one exact commit and its evidence."""

    request_id: UUID
    head_sha: str
    target: str
    diff: str
    evidence_digest: str


class Verdict(FrozenModel):
    """The owner's answer to an approval request, naming the commit they saw."""

    request_id: UUID
    decision: Decision
    head_sha: str
    actor: str
    comment: str = ""
    decided_at: datetime


class Approval(Verdict):
    """A verdict that was accepted, with what it covered."""

    target: str
    evidence_digest: str


class RunResult(FrozenModel):
    """The one final result of a completed run."""

    summary: str
    provider: str
    pull_request_url: str | None = None


class RunSnapshot(FrozenModel):
    """The product-owned state of a run, independent of any provider or engine.

    A field added later has a default, so older version 1 snapshots still load.
    """

    version: Literal[1] = 1
    run_id: UUID
    task: TaskSpec
    status: RunStatus
    stage: Stage | None
    # How many times the current stage has started; 0 before its first start.
    attempt: int = 0
    plan: tuple[str, ...] = ()
    completed_steps: tuple[CompletedStep, ...] = ()
    pending_stages: tuple[Stage, ...] = ()
    in_flight: Operation | None = None
    completed_operations: tuple[CompletedOperation, ...] = ()
    # The content hash of every handoff package this run was resumed from.
    handoffs: tuple[str, ...] = ()
    budget: Budget = Budget()
    # What the task asked for, and what planning resolved it to; a resumed run keeps
    # the pinned plan, even if the repository profile changes.
    requested_models: ModelPlan | None = None
    models: ModelPlan | None = None
    branch: str | None = None
    base_sha: str | None = None
    head_sha: str | None = None
    policy_version: str = "m2"
    skill_versions: dict[str, str] = Field(default_factory=dict)
    evidence: tuple[str, ...] = ()
    checks: tuple[CheckResult, ...] = ()
    findings: tuple[Finding, ...] = ()
    # Why the run went back to implementing, for the next implementer.
    feedback: str = ""
    approval_request: ApprovalRequest | None = None
    approvals: tuple[Approval, ...] = ()
    result: RunResult | None = None
