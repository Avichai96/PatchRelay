"""A bug fixed through the tools, with Docker checks, recovery and approval.

The model is a script, so these prove the machinery and not any model's skill.
"""

import asyncio

import pytest

from app.client.fake_provider_client import FakeProviderClient, FakeProviderConfig
from app.modules.execution.domain.provider import ProviderError, ProviderRequest, Usage
from app.modules.execution.domain.selection import ModelPlan, ModelSelection
from app.modules.execution.domain.types import Decision, Effort, Stage
from app.modules.execution.run_service.schema import ApprovalCreate
from app.modules.execution.run_service.service import RunService
from app.modules.execution.run_worker.config import RunWorkerConfig
from app.modules.execution.run_worker.profiles import ProfileStore
from app.modules.execution.run_worker.registry import ProviderRegistry
from app.modules.execution.run_worker.stages import StageExecutor, StageHooks
from app.modules.execution.run_worker.worker import RunWorker
from app.modules.execution.task_service.schema import TaskCreate
from app.modules.execution.task_service.service import TaskService
from tests.repos import DemoRepository

FIX = {"path": "calc.py", "old_text": "a - b", "new_text": "a + b"}
WRONG = {"path": "calc.py", "old_text": "a - b", "new_text": "a * b"}
REPAIR = {"path": "calc.py", "old_text": "a * b", "new_text": "a + b"}


def is_advice(request: ProviderRequest) -> bool:
    return any(tool.name == "advise" for tool in request.tools)


class ScriptedProvider(FakeProviderClient):
    """The fake provider, with the implementer's patches chosen by the test."""

    def __init__(self, *patches: dict[str, str]) -> None:
        super().__init__(FakeProviderConfig(delay_seconds=0))
        self.patches = list(patches)
        self.requests: list[ProviderRequest] = []

    def script(self, request: ProviderRequest) -> list:
        self.requests.append(request)
        if request.stage is not Stage.IMPLEMENTING or is_advice(request):
            return super().script(request)
        finish = {"outcome": "passed", "summary": "fixed", "commit_type": "fix"}
        return [("apply_patch", self.patches.pop(0)), ("finish", finish)]

    def stages(self) -> list[str]:
        return [request.stage.value for request in self.requests]


@pytest.fixture
def buggy(tmp_path_factory) -> DemoRepository:
    return DemoRepository(tmp_path_factory.mktemp("buggy"))


def worker_for(postgres, repository, provider) -> RunWorker:
    executor = StageExecutor(
        ProviderRegistry({"fake": lambda: provider}),
        ProfileStore(repository.profiles),
        repository.worktrees,
    )
    return RunWorker(postgres, executor, RunWorkerConfig())


async def submit(postgres, models: ModelPlan | None = None):
    async with postgres.session() as session:
        task = TaskCreate(repository="demo", title="Fix add()", models=models)
        return (await TaskService(session).submit(task)).run_id


async def load(postgres, run_id):
    async with postgres.session() as session:
        service = RunService(session)
        run = await service.get(run_id)
        events = await service.events_after(run_id, 0)
        return run, events


async def approve(postgres, run_id, decision=Decision.APPROVED, comment=""):
    run, _ = await load(postgres, run_id)
    request = run.snapshot["approval_request"]
    data = ApprovalCreate(
        request_id=request["request_id"],
        head_sha=request["head_sha"],
        decision=decision,
        comment=comment,
    )
    async with postgres.session() as session:
        await RunService(session).decide(run_id, data)


async def test_a_bug_is_fixed_checked_reviewed_and_delivered(postgres, buggy) -> None:
    run_id = await submit(postgres)
    provider = ScriptedProvider(FIX)
    worker = worker_for(postgres, buggy, provider)

    await worker.run_once()
    run, _ = await load(postgres, run_id)
    assert run.status == "waiting_for_approval", run.snapshot
    assert "+    return a + b" in run.snapshot["approval_request"]["diff"]
    [check] = run.snapshot["checks"]
    assert (check["status"], check["exit_code"]) == ("passed", 0)
    assert check["head_sha"] == run.snapshot["head_sha"]
    assert not await worker.run_once()  # a waiting run is not claimable

    await approve(postgres, run_id)
    await worker.run_once()

    run, events = await load(postgres, run_id)
    assert run.status == "completed"
    branch = run.snapshot["branch"]
    assert buggy.git("log", "-1", "--format=%s", branch) == "fix: Fix add()"
    assert "a - b" in buggy.git("show", "main:calc.py")
    tools = [e.data["tool"] for e in events if e.type == "tool.called"]
    assert tools == ["apply_patch", "run_check", "get_diff"]
    assert "Keep changes small." in provider.requests[0].context


async def test_a_failing_check_sends_the_run_back_to_implement(postgres, buggy) -> None:
    run_id = await submit(postgres)
    provider = ScriptedProvider(WRONG, REPAIR)

    await worker_for(postgres, buggy, provider).run_once()

    run, _ = await load(postgres, run_id)
    assert run.status == "waiting_for_approval", run.snapshot
    assert run.snapshot["budget"]["repairs_remaining"] == 1
    assert provider.stages() == ["planning", *["implementing"] * 2, "reviewing"]
    assert "AssertionError" in provider.requests[2].context
    assert buggy.git("rev-list", "--count", f"main..{run.snapshot['branch']}") == "2"


async def test_a_protected_path_is_not_written(postgres, buggy) -> None:
    run_id = await submit(postgres)
    weaken = {"path": "test_calc.py", "old_text": ", 5)", "new_text": ", -1)"}

    await worker_for(postgres, buggy, ScriptedProvider(*[weaken] * 3)).run_once()

    run, events = await load(postgres, run_id)
    assert run.status == "failed"  # the script cannot get past the refusal
    assert not any(e.data["succeeded"] for e in events if e.type == "tool.called")
    assert buggy.git("rev-parse", run.snapshot["branch"]) == run.snapshot["base_sha"]


async def test_a_commit_made_before_a_crash_is_adopted_once(postgres, buggy) -> None:
    run_id = await submit(postgres)
    provider = ScriptedProvider(FIX)
    worker = worker_for(postgres, buggy, provider)

    async def confirm() -> None:
        pass

    async def ignore(tool: str, target: str, succeeded: bool) -> None:
        pass

    # Do planning and implementing as a worker would, but "crash" before recording
    # the commit: its result is never applied.
    async with postgres.session() as session:
        claimed = await RunService(session).claim("crashing", 2)
    hooks = StageHooks(confirm, ignore)
    snapshot = claimed.snapshot
    for stage in ("planning", "implementing"):
        started = worker.workflow.start_stage(snapshot)
        snapshot = await worker._apply(claimed.lease, started)
        result = await worker.executor.execute(snapshot, hooks)
        if stage == "planning":
            done = worker.workflow.finish_stage(snapshot, result, provider="fake")
            snapshot = await worker._apply(claimed.lease, done)
    await asyncio.sleep(2.1)

    await worker.run_once()

    run, _ = await load(postgres, run_id)
    assert run.status == "waiting_for_approval", run.snapshot
    assert provider.stages() == ["planning", "implementing", "reviewing"]
    assert run.snapshot["head_sha"] == result.head_sha
    assert buggy.git("rev-list", "--count", f"main..{run.snapshot['branch']}") == "1"
    assert "Adopted" in run.snapshot["completed_steps"][1]["summary"]


async def test_a_branch_moved_after_approval_is_checked_again(postgres, buggy) -> None:
    run_id = await submit(postgres)
    worker = worker_for(postgres, buggy, ScriptedProvider(FIX))
    await worker.run_once()
    await approve(postgres, run_id)
    run, _ = await load(postgres, run_id)
    approved, branch = run.snapshot["head_sha"], run.snapshot["branch"]
    # The owner adds a commit of their own to the task branch.
    tree = buggy.git("rev-parse", f"{approved}^{{tree}}")
    moved = buggy.git("commit-tree", tree, "-p", approved, "-m", "chore: more")
    buggy.git("update-ref", f"refs/heads/{branch}", moved)

    await worker.run_once()

    run, events = await load(postgres, run_id)
    assert run.status == "waiting_for_approval", run.snapshot
    assert run.snapshot["approval_request"]["head_sha"] == moved
    assert [e.type for e in events].count("approval.invalidated") == 1
    assert [e.type for e in events].count("run.completed") == 0


async def test_requested_changes_reach_the_implementer(postgres, buggy) -> None:
    run_id = await submit(postgres)
    comment = {"path": "calc.py", "old_text": "a + b", "new_text": "a + b  # sum"}
    provider = ScriptedProvider(FIX, comment)
    worker = worker_for(postgres, buggy, provider)
    await worker.run_once()

    await approve(postgres, run_id, Decision.CHANGES_REQUESTED, "add a comment")
    await worker.run_once()

    run, _ = await load(postgres, run_id)
    assert run.status == "waiting_for_approval", run.snapshot
    assert "add a comment" in provider.requests[-2].context
    assert run.snapshot["approvals"][0]["comment"] == "add a comment"


async def test_a_retried_planning_keeps_the_branch_it_made(postgres, buggy) -> None:
    await submit(postgres)
    worker = worker_for(postgres, buggy, ScriptedProvider())

    async def confirm() -> None:
        pass

    async def ignore(tool: str, target: str, succeeded: bool) -> None:
        pass

    async with postgres.session() as session:
        claimed = await RunService(session).claim("w", 30)
    started = worker.workflow.start_stage(claimed.snapshot).snapshot
    first = await worker.executor.execute(started, StageHooks(confirm, ignore))
    buggy.git("commit", "--quiet", "--allow-empty", "--message", "chore: main moves")

    second = await worker.executor.execute(started, StageHooks(confirm, ignore))

    assert second.base_sha == first.base_sha != buggy.git("rev-parse", "main")


async def test_the_task_chooses_models_and_the_plan_is_pinned(postgres, buggy) -> None:
    strong = ModelSelection(provider="fake", model="strong", effort=Effort.HIGH)
    run_id = await submit(postgres, ModelPlan(stages={Stage.IMPLEMENTING: strong}))
    provider = ScriptedProvider(FIX)

    await worker_for(postgres, buggy, provider).run_once()

    run, _ = await load(postgres, run_id)
    chosen = {r.stage: r.selection for r in provider.requests}
    assert chosen[Stage.IMPLEMENTING] == strong
    assert chosen[Stage.PLANNING].model == "fake"
    assert run.snapshot["models"]["stages"]["implementing"]["model"] == "strong"
    steps = {s["stage"]: s["provider"] for s in run.snapshot["completed_steps"]}
    assert steps["implementing"] == "fake:strong@high"
    assert steps["checking"] == "local"


class ProfileEditingProvider(ScriptedProvider):
    """Changes the repository's models while the run is between stages."""

    def __init__(self, profiles, *patches) -> None:
        super().__init__(*patches)
        self.profiles = profiles

    def script(self, request: ProviderRequest) -> list:
        if request.stage is Stage.IMPLEMENTING:
            with self.profiles.open("a") as file:
                file.write(
                    "[repositories.demo.models]\n"
                    'default = {provider = "fake", model = "changed"}\n'
                )
        return super().script(request)


async def test_a_resumed_run_keeps_its_pinned_models(postgres, buggy) -> None:
    run_id = await submit(postgres)
    provider = ProfileEditingProvider(buggy.profiles, FIX)

    await worker_for(postgres, buggy, provider).run_once()

    run, _ = await load(postgres, run_id)
    assert run.status == "waiting_for_approval"
    assert {r.selection.model for r in provider.requests} == {"fake"}


async def test_a_provider_that_is_not_installed_blocks_the_run(postgres, buggy) -> None:
    ghost = ModelSelection(provider="ghost", model="x")
    run_id = await submit(postgres, ModelPlan(default=ghost))

    await worker_for(postgres, buggy, ScriptedProvider(FIX)).run_once()

    run, events = await load(postgres, run_id)
    assert run.status == "blocked"
    assert "stage.errored" not in [e.type for e in events]
    assert "not installed" in run.snapshot["completed_steps"][0]["summary"]


ADVISOR = ModelSelection(provider="fake", model="advisor", effort=Effort.HIGH)


class AdvisedProvider(ScriptedProvider):
    """Charges tokens for advice, or fails it, as the test chooses."""

    def __init__(self, *patches: dict[str, str], fail_advice: bool = False) -> None:
        super().__init__(*patches)
        self.fail_advice = fail_advice

    def open(self, request: ProviderRequest):
        session = super().open(request)
        if not is_advice(request):
            return session
        if self.fail_advice:
            raise ProviderError("the advisor is down")
        return CostlySession(session)

    def advice(self) -> list[ProviderRequest]:
        return [r for r in self.requests if is_advice(r)]


class CostlySession:
    """Adds a fixed cost to every turn of the session it wraps."""

    def __init__(self, session) -> None:
        self.session = session

    async def send(self, results):
        turn = await self.session.send(results)
        return turn.model_copy(
            update={"usage": Usage(input_tokens=100, output_tokens=20)}
        )


async def test_the_advisor_guides_the_implementer_and_costs_apart(
    postgres, buggy
) -> None:
    run_id = await submit(postgres, ModelPlan(advisor=ADVISOR))
    provider = AdvisedProvider(FIX)

    await worker_for(postgres, buggy, provider).run_once()

    run, events = await load(postgres, run_id)
    assert run.status == "waiting_for_approval"
    assert run.snapshot["models"]["advisor"]["model"] == "advisor"
    (asked,) = provider.advice()
    assert asked.selection == ADVISOR
    assert asked.stage is Stage.IMPLEMENTING
    assert [tool.name for tool in asked.tools] == ["advise"]
    implementing = next(
        r
        for r in provider.requests
        if r.stage is Stage.IMPLEMENTING and not is_advice(r)
    )
    assert "Fake guidance for implementing" in implementing.context
    assert "ask_advisor" in [tool.name for tool in implementing.tools]
    budget = run.snapshot["budget"]
    assert budget["advisor_tokens_remaining"] == 200_000 - 120
    assert budget["tokens_remaining"] == 2_000_000
    done = [e for e in events if e.type == "stage.completed"]
    spent = {e.stage: e.data["advisor_usage"]["input_tokens"] for e in done}
    assert spent["implementing"] == 100
    assert spent["planning"] == 0


async def test_a_repair_asks_the_advisor_about_the_feedback(postgres, buggy) -> None:
    run_id = await submit(postgres, ModelPlan(advisor=ADVISOR))
    provider = AdvisedProvider(WRONG, REPAIR)

    await worker_for(postgres, buggy, provider).run_once()

    run, _ = await load(postgres, run_id)
    assert run.status == "waiting_for_approval"
    first, second = provider.advice()
    assert "Feedback needs a repair" not in first.context
    assert "Feedback needs a repair" in second.context.rsplit("## Question", 1)[1]


async def test_an_advisor_that_fails_does_not_stop_the_run(postgres, buggy) -> None:
    run_id = await submit(postgres, ModelPlan(advisor=ADVISOR))
    provider = AdvisedProvider(FIX, fail_advice=True)

    await worker_for(postgres, buggy, provider).run_once()

    run, _ = await load(postgres, run_id)
    assert run.status == "waiting_for_approval"
    implementing = next(
        r
        for r in provider.requests
        if r.stage is Stage.IMPLEMENTING and not is_advice(r)
    )
    assert "Unavailable: the advisor is down" in implementing.context


async def test_a_run_without_an_advisor_never_asks(postgres, buggy) -> None:
    run_id = await submit(postgres)
    provider = AdvisedProvider(FIX)

    await worker_for(postgres, buggy, provider).run_once()

    run, _ = await load(postgres, run_id)
    assert provider.advice() == []
    assert run.snapshot["models"]["advisor"] is None
    assert run.snapshot["budget"]["advisor_tokens_remaining"] == 200_000
