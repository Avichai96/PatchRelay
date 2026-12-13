"""The record of one model call, for the run's usage log and its cost."""

from decimal import Decimal

from pydantic import Field

from app.modules.execution.domain.base import FrozenModel
from app.modules.execution.domain.provider import Usage
from app.modules.execution.domain.selection import ModelCatalog, ModelSelection
from app.modules.execution.domain.types import CallRole


class ModelCall(FrozenModel):
    """One provider turn: who asked, which model answered and what it consumed.

    The cost is an estimate from the catalog's prices; None when they are not known.
    """

    role: CallRole
    selection: ModelSelection
    usage: Usage
    cost: Decimal | None = Field(default=None, ge=0)

    def priced(self, catalog: ModelCatalog) -> "ModelCall":
        return self.model_copy(
            update={
                "cost": catalog.cost(
                    self.selection, self.usage.input_tokens, self.usage.output_tokens
                )
            }
        )
