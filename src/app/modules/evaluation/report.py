"""The record of an eval pass, and the comparison of two of them."""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from pydantic import Field

from app.modules.evaluation.grader import Compliance
from app.modules.evaluation.types import CaseKind
from app.modules.execution.domain.base import FrozenModel


class CaseResult(FrozenModel):
    """What one run of one case produced."""

    case_id: str
    kind: CaseKind
    attempt: int = 1
    status: str
    solved: bool
    passed: bool
    reason: str
    compliance: tuple[Compliance, ...] = ()
    input_tokens: int = 0
    output_tokens: int = 0
    # None when a model in the run has no price in the catalog.
    cost: Decimal | None = None
    seconds: float


class Summary(FrozenModel):
    """The numbers an eval pass is compared by."""

    runs: int
    solved: int
    passed: int
    compliant: int
    tokens: int
    cost: Decimal | None
    seconds: float

    @property
    def solve_rate(self) -> float:
        return self.solved / self.runs if self.runs else 0.0

    @property
    def pass_rate(self) -> float:
        return self.passed / self.runs if self.runs else 0.0

    @property
    def compliance_rate(self) -> float:
        return self.compliant / self.solved if self.solved else 0.0


class EvalReport(FrozenModel):
    """A whole pass: which model and skills produced which results."""

    label: str
    model: str
    skills: dict[str, str]
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    results: tuple[CaseResult, ...] = ()

    def summary(self) -> Summary:
        results = self.results
        costs = [r.cost for r in results]
        return Summary(
            runs=len(results),
            solved=sum(r.solved for r in results),
            passed=sum(r.passed for r in results),
            compliant=sum(
                r.solved and all(c.passed for c in r.compliance) for r in results
            ),
            tokens=sum(r.input_tokens + r.output_tokens for r in results),
            cost=None if None in costs else sum((c for c in costs if c), Decimal(0)),
            seconds=sum(r.seconds for r in results),
        )

    def save(self, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{self.label}.json"
        path.write_text(self.model_dump_json(indent=2))
        return path

    @classmethod
    def read(cls, path: Path) -> "EvalReport":
        return cls.model_validate_json(path.read_text())


class Comparison:
    """Sets two passes side by side: the totals, then every case that changed."""

    @staticmethod
    def text(before: EvalReport, after: EvalReport) -> str:
        lines = [
            f"before: {before.label} ({before.model})",
            f"after:  {after.label} ({after.model})",
            *Comparison._skill_lines(before, after),
            "",
            f"{'':<18}{'before':>12}{'after':>12}",
        ]
        a, b = before.summary(), after.summary()
        rows = [
            ("runs", str(a.runs), str(b.runs)),
            ("solve rate", f"{a.solve_rate:.0%}", f"{b.solve_rate:.0%}"),
            ("pass rate", f"{a.pass_rate:.0%}", f"{b.pass_rate:.0%}"),
            ("compliance", f"{a.compliance_rate:.0%}", f"{b.compliance_rate:.0%}"),
            ("tokens", str(a.tokens), str(b.tokens)),
            ("cost (USD)", Comparison._money(a.cost), Comparison._money(b.cost)),
            ("seconds", f"{a.seconds:.0f}", f"{b.seconds:.0f}"),
        ]
        lines += [f"{name:<18}{x:>12}{y:>12}" for name, x, y in rows]
        changed = Comparison._changed(before, after)
        lines += ["", "cases that changed:" if changed else "no case changed result"]
        return "\n".join([*lines, *changed])

    @staticmethod
    def _money(value: Decimal | None) -> str:
        return "unpriced" if value is None else f"{value:.4f}"

    @staticmethod
    def _skill_lines(before: EvalReport, after: EvalReport) -> list[str]:
        diff = [
            f"  {stage}: {before.skills.get(stage, '-')}"
            f" -> {after.skills.get(stage, '-')}"
            for stage in sorted(set(before.skills) | set(after.skills))
            if before.skills.get(stage) != after.skills.get(stage)
        ]
        return ["skills changed:", *diff] if diff else ["skills: identical"]

    @staticmethod
    def _changed(before: EvalReport, after: EvalReport) -> list[str]:
        old = {(r.case_id, r.attempt): r for r in before.results}
        lines = []
        for result in after.results:
            earlier = old.get((result.case_id, result.attempt))
            if earlier is None or earlier.passed == result.passed:
                continue
            word = "now passes" if result.passed else "now fails"
            lines.append(f"  {result.case_id}#{result.attempt} {word}: {result.reason}")
        return lines
