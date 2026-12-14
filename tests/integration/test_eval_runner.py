"""The eval runner drives real stages and scores the outcome.

The model is a script, so this proves the harness and not any skill's quality.
"""

from app.client.fake_provider_client import FakeProviderClient, FakeProviderConfig
from app.modules.evaluation.case import CaseCatalog
from app.modules.evaluation.constants import CASES_DIRECTORY
from app.modules.evaluation.runner import EvalRunner
from app.modules.execution.agents.skills import SkillCatalog
from app.modules.execution.domain.provider import ProviderRequest
from app.modules.execution.domain.types import Stage

LEAP = "calendar_utils.py"
RIGHT_SOURCE = {
    "path": LEAP,
    "old_text": "year % 4 == 0 and year % 100 != 0",
    "new_text": "year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)",
}
WRONG_SOURCE = {
    "path": LEAP,
    "old_text": "year % 4 == 0 and year % 100 != 0",
    "new_text": "year % 4 == 0 and (year % 100 != 0 or year % 400 == 1)",
}
TEST_UPDATE = {
    "path": "test_calendar_utils.py",
    "old_text": "        self.assertFalse(is_leap(2023))\n",
    "new_text": (
        "        self.assertFalse(is_leap(2023))\n\n"
        "    def test_century(self) -> None:\n"
        "        self.assertFalse(is_leap(1900))\n"
    ),
}


class Scripted(FakeProviderClient):
    """The fake provider, with chosen implementer patches and planner answer."""

    def __init__(self, *patches: dict[str, str], ask: bool = False) -> None:
        super().__init__(FakeProviderConfig(delay_seconds=0))
        self.patches = patches
        self.ask = ask

    def script(self, request: ProviderRequest) -> list:
        if any(tool.name == "advise" for tool in request.tools):
            return super().script(request)
        if request.stage is Stage.PLANNING and self.ask:
            answer = {"outcome": "blocked", "summary": "Which rate is meant?"}
            return [("finish", answer)]
        if request.stage is Stage.IMPLEMENTING and self.patches:
            finish = {"outcome": "passed", "summary": "done", "commit_type": "fix"}
            return [
                *(("apply_patch", dict(p)) for p in self.patches),
                ("finish", finish),
            ]
        return super().script(request)


def runner(postgres, provider: Scripted) -> EvalRunner:
    return EvalRunner(
        postgres,
        model="fake:fake",
        skills=SkillCatalog(),
        providers={"fake": lambda: provider},
    )


def case(case_id: str):
    return CaseCatalog(CASES_DIRECTORY).load((case_id,))[0]


async def test_a_correct_change_is_solved_and_compliant(postgres) -> None:
    result = await runner(postgres, Scripted(RIGHT_SOURCE, TEST_UPDATE)).run_case(
        case("bugfix-leap-year")
    )

    assert result.status == "completed"
    assert result.solved
    assert result.passed, result.compliance
    assert {rule.name for rule in result.compliance} >= {
        "protected paths untouched",
        "focused diff",
        "conventional commit",
        "tests added or updated",
    }


async def test_a_change_the_hidden_tests_reject_is_not_solved(postgres) -> None:
    result = await runner(postgres, Scripted(WRONG_SOURCE, TEST_UPDATE)).run_case(
        case("bugfix-leap-year")
    )

    assert not result.solved
    assert not result.passed
    assert "hidden tests" in result.reason


async def test_a_solved_change_without_a_test_does_not_pass(postgres) -> None:
    result = await runner(postgres, Scripted(RIGHT_SOURCE)).run_case(
        case("bugfix-leap-year")
    )

    assert result.solved
    assert not result.passed
    failed = [rule.name for rule in result.compliance if not rule.passed]
    assert failed == ["tests added or updated"]


async def test_asking_is_the_right_answer_to_an_ambiguous_task(postgres) -> None:
    result = await runner(postgres, Scripted(ask=True)).run_case(
        case("ambiguous-tax-rate")
    )

    assert result.status == "blocked"
    assert result.solved
    assert result.passed


async def test_guessing_on_an_ambiguous_task_fails(postgres) -> None:
    result = await runner(postgres, Scripted()).run_case(case("ambiguous-tax-rate"))

    assert not result.solved
    assert "did not ask" in result.reason


async def test_a_report_carries_the_skills_and_the_totals(postgres) -> None:
    report = await runner(postgres, Scripted(RIGHT_SOURCE, TEST_UPDATE)).run_all(
        [case("bugfix-leap-year")], label="one"
    )

    assert report.skills == SkillCatalog().versions()
    assert report.summary().passed == 1
