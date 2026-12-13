"""Which model plays each stage, and at what effort.

A selection is product data, independent of any vendor. A catalog says which effort
levels a known model offers, so a request the model cannot honor degrades to the
nearest level it can, and says so.
"""

from collections.abc import Sequence
from decimal import Decimal
from typing import Self

from pydantic import Field

from app.modules.execution.domain.base import FrozenModel
from app.modules.execution.domain.constants import (
    EFFORT_ORDER,
    MODEL_STAGES,
    TOKENS_PER_PRICE_UNIT,
)
from app.modules.execution.domain.types import Effort, Stage


class ModelSelection(FrozenModel):
    """One provider, one of its models and, optionally, an effort level."""

    provider: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    model: str = Field(min_length=1, max_length=200)
    # None leaves the choice to the provider's own default.
    effort: Effort | None = None

    @classmethod
    def parse(cls, text: str) -> Self:
        """Read `provider:model` or `provider:model@effort`.

        Model ids may hold colons, so only the first one splits the provider off.
        """
        provider, separator, rest = text.strip().partition(":")
        if not separator or not rest:
            raise ValueError("a model selection reads provider:model[@effort]")
        model, _, level = rest.rpartition("@")
        if not model:
            return cls(provider=provider, model=rest)
        return cls(provider=provider, model=model, effort=Effort(level))

    def label(self) -> str:
        suffix = f"@{self.effort}" if self.effort else ""
        return f"{self.provider}:{self.model}{suffix}"


class ModelPlan(FrozenModel):
    """Selections for a whole run, or for part of one when it is a request layer."""

    default: ModelSelection | None = None
    stages: dict[Stage, ModelSelection] = Field(default_factory=dict)
    # The implementer's models for its 1st, 2nd... repair, each stronger than the last;
    # the last one serves any repair after it. Empty keeps the stage's own model.
    repair: tuple[ModelSelection, ...] = ()
    # The model that advises the executors; None means no advice.
    advisor: ModelSelection | None = None

    def for_stage(self, stage: Stage) -> ModelSelection | None:
        return self.stages.get(stage) or self.default


class ModelInfo(FrozenModel):
    """What the catalog knows about one model."""

    provider: str
    model: str
    efforts: tuple[Effort, ...] = ()
    # Prices per million tokens; unknown when absent, and then no cost is estimated.
    input_per_million: Decimal | None = Field(default=None, ge=0)
    output_per_million: Decimal | None = Field(default=None, ge=0)


class ModelCatalog:
    """The models the owner has described; any other model is passed through."""

    def __init__(self, models: Sequence[ModelInfo] = ()) -> None:
        self.models = {(m.provider, m.model): m for m in models}

    def normalize(self, selection: ModelSelection) -> tuple[ModelSelection, str]:
        """Return the selection a model can honor, and a note when it changed."""
        info = self.models.get((selection.provider, selection.model))
        if info is None or selection.effort is None or selection.effort in info.efforts:
            return selection, ""
        nearest = self._nearest(selection.effort, info.efforts)
        offered = nearest.value if nearest else "no effort setting"
        note = (
            f"{selection.model} does not offer effort {selection.effort};"
            f" using {offered}"
        )
        return selection.model_copy(update={"effort": nearest}), note

    def cost(
        self, selection: ModelSelection, input_tokens: int, output_tokens: int
    ) -> Decimal | None:
        """Estimate what a call cost, or None when the model's prices are unknown."""
        info = self.models.get((selection.provider, selection.model))
        if (
            info is None
            or info.input_per_million is None
            or info.output_per_million is None
        ):
            return None
        return (
            info.input_per_million * input_tokens
            + info.output_per_million * output_tokens
        ) / TOKENS_PER_PRICE_UNIT

    @staticmethod
    def _nearest(wanted: Effort, offered: tuple[Effort, ...]) -> Effort | None:
        if not offered:
            return None
        rank = EFFORT_ORDER.index
        # On a tie the lower level wins, which costs less.
        return min(offered, key=lambda e: (abs(rank(e) - rank(wanted)), rank(e)))

    def pin(
        self, layers: Sequence[ModelPlan | None], fallback: ModelSelection
    ) -> tuple[ModelPlan, tuple[str, ...]]:
        """Resolve every model stage once, from the highest layer that names it.

        Layers run from the task, to the repository profile; the fallback is the
        worker's default.
        """
        stages: dict[Stage, ModelSelection] = {}
        notes: list[str] = []
        for stage in MODEL_STAGES:
            chosen = next(
                (s for plan in layers if plan and (s := plan.for_stage(stage))),
                fallback,
            )
            stages[stage], note = self.normalize(chosen)
            if note:
                notes.append(f"{stage}: {note}")
        advisor = next((p.advisor for p in layers if p and p.advisor), None)
        if advisor is not None:
            advisor, note = self.normalize(advisor)
            if note:
                notes.append(f"advisor: {note}")
        ladder = next((p.repair for p in layers if p and p.repair), ())
        repair: list[ModelSelection] = []
        for rung in ladder:
            normalized, note = self.normalize(rung)
            repair.append(normalized)
            if note:
                notes.append(f"repair: {note}")
        plan = ModelPlan(stages=stages, repair=tuple(repair), advisor=advisor)
        return plan, tuple(notes)
