"""Add up what a run's model calls consumed, from its event log."""

from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal

from pydantic import ValidationError

from app.modules.execution.domain.calls import ModelCall
from app.modules.execution.domain.types import EventType
from app.modules.execution.run_service.model import RunEvent
from app.modules.execution.run_service.schema import ModelUsage, UsageRead


class UsageReport:
    """Reads the calls that completed stages recorded.

    Calls of a stage that raised an error are not in the log, so they are not here.
    """

    def build(self, events: Sequence[RunEvent]) -> UsageRead:
        calls = [call for event in events for call in self._calls(event)]
        rows: dict[tuple[str, str, str | None, str], list[ModelCall]] = defaultdict(
            list
        )
        for call in calls:
            selection = call.selection
            effort = selection.effort.value if selection.effort else None
            key = (call.role.value, selection.provider, effort, selection.model)
            rows[key].append(call)
        return UsageRead(
            calls=len(calls),
            input_tokens=sum(c.usage.input_tokens for c in calls),
            output_tokens=sum(c.usage.output_tokens for c in calls),
            estimated_cost=self._cost(calls),
            unpriced_calls=sum(1 for c in calls if c.cost is None),
            by_model=[
                ModelUsage(
                    role=role,
                    provider=provider,
                    model=model,
                    effort=effort,
                    calls=len(group),
                    input_tokens=sum(c.usage.input_tokens for c in group),
                    output_tokens=sum(c.usage.output_tokens for c in group),
                    estimated_cost=self._cost(group),
                )
                for (role, provider, effort, model), group in sorted(
                    rows.items(), key=lambda item: tuple(map(str, item[0]))
                )
            ],
        )

    @staticmethod
    def _calls(event: RunEvent) -> list[ModelCall]:
        if event.type != EventType.STAGE_COMPLETED:
            return []
        try:
            return [ModelCall.model_validate(c) for c in event.data.get("calls", [])]
        except ValidationError:
            # An event of another version is skipped, never a reason to hide the rest.
            return []

    @staticmethod
    def _cost(calls: Sequence[ModelCall]) -> Decimal | None:
        costs = [call.cost for call in calls if call.cost is not None]
        return sum(costs, Decimal(0)) if costs else None
