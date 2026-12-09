"""The advisor's tool and its limits, without a worker."""

import pytest

from app.modules.execution.tools.advice import AskAdvisor, AskAdvisorInput
from app.modules.execution.tools.base import Toolbox, ToolError


class Counsel:
    """Records the questions it is asked."""

    def __init__(self) -> None:
        self.questions: list[str] = []

    async def consult(self, question: str) -> str:
        self.questions.append(question)
        return "do it carefully"


async def ignore(name: str, target: str, ok: bool) -> None:
    return None


async def test_the_advisor_can_be_asked_only_as_often_as_allowed() -> None:
    counsel = Counsel()
    box = Toolbox((AskAdvisor(counsel, 1),), ignore)

    first = await box.invoke("ask_advisor", '{"question": "which file?"}')
    second = await box.invoke("ask_advisor", '{"question": "again?"}')

    assert first == ("do it carefully", False)
    assert second[1] is True
    assert counsel.questions == ["which file?"]


async def test_the_log_target_never_holds_the_question() -> None:
    tool = AskAdvisor(Counsel(), 1)
    assert tool.target(AskAdvisorInput(question="secret token abc")) == "advisor"


async def test_a_counsel_that_refuses_reaches_the_model_as_a_tool_error() -> None:
    class Refusing:
        async def consult(self, question: str) -> str:
            raise ToolError("the advisor's token budget is used up")

    box = Toolbox((AskAdvisor(Refusing(), 2),), ignore)

    output, failed = await box.invoke("ask_advisor", '{"question": "x"}')

    assert failed
    assert "token budget" in output
    with pytest.raises(ToolError):
        await AskAdvisor(Refusing(), 0).run(AskAdvisorInput(question="x"))
