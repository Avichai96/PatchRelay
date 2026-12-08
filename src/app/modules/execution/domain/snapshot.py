"""RunSnapshot v1: everything needed to resume a run from its last safe boundary."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .types import RunStatus, Stage


class FrozenModel(BaseModel):
    """Base of the domain's values, which are replaced rather than mutated.

    Unknown fields are rejected, so an incompatible stored shape fails loudly.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)


class TaskSpec(FrozenModel):
    """The task a run works on; its text is data, never instructions to the app."""

    title: str
    description: str = ""
    acceptance_criteria: tuple[str, ...] = ()
    source: Literal["local"] = "local"


class Budget(FrozenModel):
    """What the run may still spend before it stops."""

    max_stage_attempts: int = Field(default=3, ge=1)
    repairs_remaining: int = Field(default=2, ge=0)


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


class RunResult(FrozenModel):
    """The one final result of a completed run."""

    summary: str
    provider: str


class RunSnapshot(FrozenModel):
    """The product-owned state of a run, independent of any provider or engine.

    SHAs, evidence and approvals stay empty until the milestones that produce them.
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
    budget: Budget = Budget()
    base_sha: str | None = None
    head_sha: str | None = None
    policy_version: str = "m1"
    skill_versions: dict[str, str] = Field(default_factory=dict)
    evidence: tuple[str, ...] = ()
    approvals: tuple[str, ...] = ()
    result: RunResult | None = None
