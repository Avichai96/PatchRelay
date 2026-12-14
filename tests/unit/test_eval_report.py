"""Reports are compared by totals and by the cases whose result changed."""

from decimal import Decimal
from pathlib import Path

from app.modules.evaluation.grader import Compliance
from app.modules.evaluation.report import CaseResult, Comparison, EvalReport
from app.modules.evaluation.types import CaseKind


def result(case_id: str, *, passed: bool, cost: str | None = "0.10") -> CaseResult:
    return CaseResult(
        case_id=case_id,
        kind=CaseKind.BUGFIX,
        status="completed",
        solved=True,
        passed=passed,
        reason="the hidden tests pass" if passed else "the hidden tests failed",
        compliance=(Compliance(name="focused diff", passed=passed),),
        input_tokens=1000,
        output_tokens=100,
        cost=Decimal(cost) if cost else None,
        seconds=30,
    )


def report(label: str, skill: str, *results: CaseResult) -> EvalReport:
    return EvalReport(
        label=label,
        model="fake:fake",
        skills={"implementing": skill},
        results=results,
    )


def test_the_summary_counts_solved_passed_and_compliant() -> None:
    summary = report(
        "a", "1@x", result("one", passed=True), result("two", passed=False)
    ).summary()
    assert (summary.runs, summary.solved, summary.passed, summary.compliant) == (
        2,
        2,
        1,
        1,
    )
    assert summary.tokens == 2200
    assert summary.cost == Decimal("0.20")


def test_a_missing_price_makes_the_total_unknown_not_zero() -> None:
    summary = report("a", "1@x", result("one", passed=True, cost=None)).summary()
    assert summary.cost is None


def test_a_report_round_trips_through_its_file(tmp_path: Path) -> None:
    original = report("round", "1@x", result("one", passed=True))
    assert EvalReport.read(original.save(tmp_path)) == original


def test_the_comparison_names_the_skill_and_the_cases_that_changed() -> None:
    before = report(
        "base", "1@aaa", result("one", passed=True), result("two", passed=False)
    )
    after = report(
        "tuned", "1@bbb", result("one", passed=False), result("two", passed=True)
    )
    text = Comparison.text(before, after)
    assert "implementing: 1@aaa -> 1@bbb" in text
    assert "one#1 now fails" in text
    assert "two#1 now passes" in text


def test_identical_reports_show_no_change() -> None:
    same = report("x", "1@a", result("one", passed=True))
    text = Comparison.text(same, same)
    assert "skills: identical" in text
    assert "no case changed result" in text
