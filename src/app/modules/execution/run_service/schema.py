"""Response schemas for the run service, and the lease a worker holds."""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from app.modules.execution.domain.handoff import HandoffPackage
from app.modules.execution.domain.selection import ModelPlan
from app.modules.execution.domain.snapshot import RunSnapshot
from app.modules.execution.domain.types import (
    Decision,
    EventType,
    RunStatus,
    Stage,
)
from app.modules.execution.run_service.constants import MAX_COMMENT_LENGTH
from app.modules.execution.run_service.types import RunId


class RunRead(BaseModel):
    """Response body for a run: its state, lease and snapshot."""

    model_config = ConfigDict(from_attributes=True)

    id: RunId
    task_id: RunId
    status: RunStatus
    stage: Stage | None
    last_event_seq: int
    lease_owner: str | None
    lease_generation: int
    lease_expires_at: datetime | None
    snapshot: RunSnapshot
    created_at: datetime
    updated_at: datetime


class RunEventRead(BaseModel):
    """One entry of a run's event log, as the stream sends it."""

    model_config = ConfigDict(from_attributes=True)

    run_id: RunId
    seq: int
    type: EventType
    schema_version: int
    component: str
    stage: Stage | None
    attempt: int
    data: dict[str, JsonValue]
    created_at: datetime


class ApprovalCreate(BaseModel):
    """Request body that answers an approval request.

    It names the request and the head the caller saw, so a stale answer is refused.
    """

    model_config = ConfigDict(extra="forbid")

    request_id: RunId
    head_sha: str = Field(pattern=r"^[0-9a-f]{40,64}$")
    decision: Decision
    comment: str = Field(
        default="", max_length=MAX_COMMENT_LENGTH, pattern=r"^[^\x00]*$"
    )


class HandoffCreate(BaseModel):
    """Request body that gives a run to other models.

    The package is sealed by its hash, so the new models travel beside it.
    """

    model_config = ConfigDict(extra="forbid")

    package: HandoffPackage
    # None keeps the models the run already has pinned.
    models: ModelPlan | None = None


class ApprovalRead(BaseModel):
    """Response body for a recorded decision."""

    model_config = ConfigDict(from_attributes=True)

    run_id: RunId
    request_id: RunId
    decision: Decision
    head_sha: str
    target: str
    actor: str
    comment: str
    decided_at: datetime


class Lease(BaseModel):
    """Proof of ownership that every worker write must present."""

    model_config = ConfigDict(frozen=True)

    run_id: RunId
    worker_id: str
    generation: int


class ClaimedRun(BaseModel):
    """A run a worker just claimed, with the state to resume from."""

    model_config = ConfigDict(frozen=True)

    lease: Lease
    snapshot: RunSnapshot


class ModelUsage(BaseModel):
    """What the calls of one role, model and effort consumed."""

    role: str
    provider: str
    model: str
    effort: str | None
    calls: int
    input_tokens: int
    output_tokens: int
    estimated_cost: Decimal | None


class UsageRead(BaseModel):
    """What a run's model calls consumed, and what that probably cost.

    The cost sums only calls whose model has prices in the catalog; unpriced_calls
    says how many were left out, so a missing price is never read as zero.
    """

    calls: int
    input_tokens: int
    output_tokens: int
    estimated_cost: Decimal | None
    unpriced_calls: int
    by_model: list[ModelUsage]
