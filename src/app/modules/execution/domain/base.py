"""The base of the domain's values."""

from pydantic import BaseModel, ConfigDict


class FrozenModel(BaseModel):
    """Base of the domain's values, which are replaced rather than mutated.

    Unknown fields are rejected, so an incompatible stored shape fails loudly.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
