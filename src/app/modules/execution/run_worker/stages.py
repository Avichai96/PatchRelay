"""Do the work of one stage on a disposable worktree of the run's branch.

Nothing here decides a transition; each method reports a StageResult.
"""

import asyncio
import contextlib
import json
import shutil
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.client.docker_client import DockerClient
from app.client.git_client import GitClient, GitClientError
from app.client.github_client import GitHubClient
from app.modules.execution.agents import (
    Advisor,
    ImplementerAgent,
    PlannerAgent,
    ReviewerAgent,
)
from app.modules.execution.agents.constants import ASK_LIMIT
from app.modules.execution.agents.skills import SkillCatalog
from app.modules.execution.domain.handoff import HandoffPackage
from app.modules.execution.domain.profile import RepositoryProfile
from app.modules.execution.domain.provider import (
    ModelProvider,
    ProviderError,
    UsageLimitError,
)
from app.modules.execution.domain.result import StageResult
from app.modules.execution.domain.selection import (
    ModelPlan,
    ModelSelection,
)
from app.modules.execution.domain.snapshot import Budget, CheckResult, RunSnapshot
from app.modules.execution.domain.types import (
    CheckStatus,
    OperationKind,
    Stage,
    StageOutcome,
)
from app.modules.execution.run_worker.constants import (
    MAX_CONTEXT_DIFF_CHARS,
    STEP_TRAILER,
)
from app.modules.execution.run_worker.profiles import ProfileError, ProfileStore
from app.modules.execution.run_worker.publisher import Publisher
from app.modules.execution.run_worker.registry import (
    ProviderRegistry,
    ProviderUnavailableError,
)
from app.modules.execution.tools.advice import AskAdvisor
from app.modules.execution.tools.base import (
    Tool,
    Toolbox,
    ToolError,
    ToolListener,
)
from app.modules.execution.tools.checks import RunCheck
from app.modules.execution.tools.files import (
    ApplyPatch,
    GetDiff,
    ReadFile,
    SearchCode,
    TextFile,
)
from app.modules.execution.tools.workspace import Workspace


@dataclass(frozen=True)
class StageHooks:
    """What a stage needs from the lease holder while it works."""

    # Raises when the lease is gone; called before the branch moves.
    confirm_lease: Callable[[], Awaitable[None]]
    on_tool: ToolListener


@dataclass(frozen=True)
class StageJob:
    """One stage to execute, with its profile already loaded."""

    snapshot: RunSnapshot
    operation_id: str
    profile: RepositoryProfile
    hooks: StageHooks
    # Collects what advice cost; None when the run has no advisor.
    advisor: Advisor | None = None
    # How many models of the failover list already hit their usage limit.
    failed_over: int = 0


class StageExecutor:
    """Executes stages with agents, Docker checks and git.

    A commit is the recovery point: it is found again on the branch if the worker
    stops before recording it.
    """

    def __init__(  # noqa: PLR0913 - each client is injected, so tests swap it
        self,
        providers: ProviderRegistry,
        profiles: ProfileStore,
        worktree_root: Path,
        *,
        git: GitClient | None = None,
        docker: DockerClient | None = None,
        github: GitHubClient | None = None,
        skills: SkillCatalog | None = None,
    ) -> None:
        self.providers = providers
        self.profiles = profiles
        self.worktree_root = worktree_root
        self.git = git or GitClient()
        self.docker = docker or DockerClient()
        self.publisher = Publisher(self.git, github or GitHubClient())
        self.skills = skills or SkillCatalog()

    async def sweep(self, older_than_seconds: float) -> int:
        """Remove worktrees a killed worker left behind; return how many.

        A directory is stale once it is older than a stage may run, so a live stage
        of another worker on the same root is never touched.
        """
        removed = await asyncio.to_thread(self._remove_stale, older_than_seconds)
        for profile in self.profiles.all():
            await self.git.prune_worktrees(profile.path)
        return removed

    def _remove_stale(self, older_than_seconds: float) -> int:
        if not self.worktree_root.is_dir():
            return 0
        cutoff = time.time() - older_than_seconds
        removed = 0
        for run_dir in self.worktree_root.iterdir():
            for attempt in run_dir.iterdir() if run_dir.is_dir() else ():
                if attempt.is_dir() and attempt.stat().st_mtime < cutoff:
                    shutil.rmtree(attempt, ignore_errors=True)
                    removed += 1
            # Only an empty directory goes; a live attempt keeps its parent.
            with contextlib.suppress(OSError):
                run_dir.rmdir()
        return removed

    async def execute(self, snapshot: RunSnapshot, hooks: StageHooks) -> StageResult:
        if snapshot.in_flight is None or snapshot.stage is None:
            return self._blocked("no stage has started")
        if snapshot.task.repository is None:
            return self._blocked("the task names no repository")
        try:
            profile = self.profiles.get(snapshot.task.repository)
        except ProfileError as error:
            return self._blocked(str(error))
        try:
            plan = snapshot.models or self._pin_for(snapshot, profile)[0]
            job = StageJob(snapshot, snapshot.in_flight.operation_id, profile, hooks)
            skipped: list[str] = []
            for failed_over in range(len(plan.failover)):
                # A stage that stopped on a usage limit made no commit, so running
                # it again on the next model is as safe as a retry.
                with contextlib.suppress(UsageLimitError):
                    return await self._attempt(
                        replace(job, failed_over=failed_over), skipped
                    )
            # The last model's own error is raised as it is.
            return await self._attempt(
                replace(job, failed_over=len(plan.failover)), skipped
            )
        except ProviderUnavailableError as error:
            # Retrying cannot install or configure a provider.
            return self._blocked(str(error))

    async def _attempt(self, job: StageJob, skipped: list[str]) -> StageResult:
        """Run the stage on the model that `job.failed_over` selects."""
        stage = job.snapshot.stage
        if stage is None:
            return self._blocked("no stage has started")
        job = replace(job, advisor=self._advisor(job.snapshot, job.profile))
        try:
            result = await self._stage(job, stage)
        except UsageLimitError:
            skipped.append(self._model(job, stage)[1].label())
            raise
        result = self._account(result, job.advisor)
        if not skipped:
            return result
        note = f"Usage limit reached on {', '.join(skipped)}; used {result.provider}."
        summary = f"{result.summary} {note}"[:4000]
        return result.model_copy(update={"summary": summary})

    def _account(self, result: StageResult, advisor: Advisor | None) -> StageResult:
        """Add the advisor's usage, and price every call of the stage."""
        calls = (*result.calls, *(advisor.calls if advisor else ()))
        update: dict[str, Any] = {
            "calls": tuple(call.priced(self.providers.catalog) for call in calls)
        }
        if advisor is not None:
            update["advisor_usage"] = advisor.usage
        return result.model_copy(update=update)

    async def _plan(self, job: StageJob) -> StageResult:
        repository = job.profile.path
        branch = f"patchrelay/{job.snapshot.run_id}"
        base = job.snapshot.base_sha or await self.git.resolve(
            repository, job.profile.base_branch
        )
        # An earlier attempt may have made the branch; its commit stays the base,
        # even if the base branch has moved since.
        if not await self.git.move_branch(repository, branch, base):
            base = await self.git.resolve(repository, branch)
        async with self._worktree(job, base) as workspace:
            context = await self._context(job, workspace)
            if job.advisor is not None:
                job.advisor.context = context
            agent = PlannerAgent(
                *self._model(job, PlannerAgent.stage),
                self._toolbox(PlannerAgent.tool_names, job, workspace, base),
                self.skills.skill(PlannerAgent.stage),
            )
            result = await agent.run(job.snapshot, job.operation_id, context)
        plan, notes = self._pin(job)
        summary = " ".join([result.summary, *notes])[:4000]
        return result.model_copy(
            update={
                "branch": branch,
                "base_sha": base,
                "head_sha": base,
                "models": plan,
                "summary": summary,
            }
        )

    async def _stage(self, job: StageJob, stage: Stage) -> StageResult:
        handlers = {
            Stage.PLANNING: self._plan,
            Stage.IMPLEMENTING: self._implement,
            Stage.CHECKING: self._check,
            Stage.REVIEWING: self._review,
            Stage.DELIVERING: self._deliver,
        }
        result = await self._reconcile(job) or await handlers[stage](job)
        if job.snapshot.models is None and result.models is None:
            # After a handoff the new models are resolved once, here.
            result = result.model_copy(update={"models": self._pin(job)[0]})
        return result

    async def _reconcile(self, job: StageJob) -> StageResult | None:
        """Check what the snapshot says was done against Git; block on a mismatch.

        It runs before every stage, and it is what makes a handed-over run safe to
        continue: its commits must exist, descend from the base and include the
        ledger's last commit.
        """
        snapshot = job.snapshot
        if not (snapshot.branch and snapshot.base_sha and snapshot.head_sha):
            return None
        repository = job.profile.path
        try:
            for operation in snapshot.completed_operations:
                await self.git.resolve(repository, operation.ref)
            await self.git.resolve(repository, snapshot.head_sha)
        except GitClientError:
            return self._blocked("a commit the run recorded is not in the repository")
        if not await self.git.is_ancestor(
            repository, snapshot.base_sha, snapshot.head_sha
        ):
            return self._blocked("the recorded head does not descend from the base")
        commits = [
            op.ref
            for op in snapshot.completed_operations
            if op.kind is OperationKind.COMMIT
        ]
        # The owner may add commits of their own, so the head only has to contain it.
        if commits and not await self.git.is_ancestor(
            repository, commits[-1], snapshot.head_sha
        ):
            return self._blocked("the recorded head lacks the last commit made")
        return None

    def _pin(self, job: StageJob) -> tuple[ModelPlan, tuple[str, ...]]:
        return self._pin_for(job.snapshot, job.profile)

    def _pin_for(
        self, snapshot: RunSnapshot, profile: RepositoryProfile
    ) -> tuple[ModelPlan, tuple[str, ...]]:
        # The worker's own advisor is the last layer, after task and repository.
        layers = (
            snapshot.requested_models,
            profile.models,
            ModelPlan(advisor=self.providers.advisor),
        )
        return self.providers.catalog.pin(layers, self.providers.default)

    def _model(
        self, job: StageJob, stage: Stage
    ) -> tuple[ModelProvider, ModelSelection]:
        """Return the adapter and selection of a stage; the pinned plan decides."""
        plan = job.snapshot.models or self._pin(job)[0]
        selection = self._rung(job.snapshot, plan, stage) or plan.stages[stage]
        if job.failed_over:
            selection = plan.failover[job.failed_over - 1]
        return self.providers.get(selection.provider), selection

    @staticmethod
    def _rung(
        snapshot: RunSnapshot, plan: ModelPlan, stage: Stage
    ) -> ModelSelection | None:
        """Return the ladder's model for this repair, or None for the stage's own.

        Each repair the run spent moves one rung up; a round the owner asked for
        spends none and starts again from the stage's own model.
        """
        spent = Budget().repairs_remaining - snapshot.budget.repairs_remaining
        if stage is not Stage.IMPLEMENTING or not snapshot.feedback or spent < 1:
            return None
        if not plan.repair:
            return None
        return plan.repair[min(spent, len(plan.repair)) - 1]

    def _advisor(
        self, snapshot: RunSnapshot, profile: RepositoryProfile
    ) -> Advisor | None:
        plan = snapshot.models or self._pin_for(snapshot, profile)[0]
        if plan.advisor is None or snapshot.stage is None or snapshot.in_flight is None:
            return None
        return Advisor(
            self.providers.get(plan.advisor.provider),
            plan.advisor,
            stage=snapshot.stage,
            operation_id=snapshot.in_flight.operation_id,
            tokens_remaining=snapshot.budget.advisor_tokens_remaining,
        )

    @staticmethod
    async def _consult(job: StageJob, context: str) -> str:
        """Ask for guidance before implementing, or before repairing on feedback.

        An advisor that cannot answer costs the run its advice, not the stage.
        """
        if job.advisor is None:
            return context
        job.advisor.context = context
        question = (
            "Feedback needs a repair. Say what is wrong and how to fix it."
            if job.snapshot.feedback
            else "Say how to implement the plan, and what could go wrong."
        )
        try:
            guidance = await job.advisor.consult(question)
        except (ProviderError, ToolError) as error:
            return f"{context}\n\n## Advisor guidance\nUnavailable: {error}"
        return f"{context}\n\n## Advisor guidance\n{guidance}"

    async def _implement(self, job: StageJob) -> StageResult:
        repository, branch, base, head = self._refs(job)
        step = f"{job.snapshot.run_id}:{len(job.snapshot.completed_steps)}"
        current = await self.git.resolve(repository, branch)
        if current != head:
            return await self._adopt(job, current, step)
        async with self._worktree(job, head) as workspace:
            context = await self._context(job, workspace)
            context = await self._consult(job, context)
            agent = ImplementerAgent(
                *self._model(job, ImplementerAgent.stage),
                self._toolbox(ImplementerAgent.tool_names, job, workspace, base),
                self.skills.skill(ImplementerAgent.stage),
            )
            result = await agent.run(job.snapshot, job.operation_id, context)
            if result.outcome is not StageOutcome.PASSED:
                return result
            title = " ".join(job.snapshot.task.title.split())
            message = f"{result.commit_type}: {title}"[:72]
            commit = await self.git.commit_all(
                workspace.root, f"{message}\n\n{STEP_TRAILER}: {step}\n"
            )
            if commit is None:
                return self._blocked("the implementer changed nothing", result)
            await job.hooks.confirm_lease()
            if not await self.git.move_branch(repository, branch, commit, head):
                raise GitClientError("the task branch moved during the stage")
        return result.model_copy(update={"head_sha": commit})

    async def _adopt(self, job: StageJob, current: str, step: str) -> StageResult:
        """Take over a commit this step made before its result was recorded."""
        parent, message = await self.git.parent_and_message(job.profile.path, current)
        if parent != job.snapshot.head_sha or f"{STEP_TRAILER}: {step}" not in message:
            return self._blocked("the task branch was changed outside PatchRelay")
        return StageResult(
            outcome=StageOutcome.PASSED,
            summary=f"Adopted the commit {current[:12]} made before an interruption",
            head_sha=current,
        )

    async def _check(self, job: StageJob) -> StageResult:
        _, _, _, head = self._refs(job)
        if not job.profile.checks:
            return self._blocked("the repository profile registers no checks")
        results: list[CheckResult] = []
        async with self._worktree(job, head) as workspace:
            for check in job.profile.checks:
                ran = await self.docker.run(check, workspace.root)
                await job.hooks.on_tool(
                    "run_check", check.id, ran.status is CheckStatus.PASSED
                )
                results.append(
                    CheckResult(
                        check_id=check.id,
                        status=ran.status,
                        command=check.argv,
                        exit_code=ran.exit_code,
                        duration_seconds=round(ran.duration_seconds, 3),
                        output=ran.output,
                        attempt=job.snapshot.attempt,
                        head_sha=head,
                    )
                )
        bad = [r for r in results if r.status is not CheckStatus.PASSED]
        outcome = StageOutcome.PASSED
        summary = f"{len(results)} checks passed"
        if bad:
            blocked = [r.check_id for r in bad if r.status is CheckStatus.BLOCKED]
            outcome = StageOutcome.BLOCKED if blocked else StageOutcome.CHANGES_NEEDED
            names = ", ".join(f"{r.check_id} {r.status}" for r in bad)
            summary = f"checks did not pass: {names}"
        return StageResult(
            outcome=outcome,
            summary=summary,
            checks=tuple(results),
            feedback="\n\n".join(
                f"Check {r.check_id} {r.status}:\n{r.output}" for r in bad
            ),
        )

    async def _review(self, job: StageJob) -> StageResult:
        repository, _, base, head = self._refs(job)
        diff = await self.git.diff(repository, base, head)
        async with self._worktree(job, head) as workspace:
            agent = ReviewerAgent(
                *self._model(job, ReviewerAgent.stage),
                self._toolbox(ReviewerAgent.tool_names, job, workspace, base),
                self.skills.skill(ReviewerAgent.stage),
            )
            context = await self._context(job, workspace, diff=diff)
            result = await agent.run(job.snapshot, job.operation_id, context)
        return result.model_copy(update={"diff": diff})

    async def _deliver(self, job: StageJob) -> StageResult:
        repository, branch, _, _ = self._refs(job)
        if not job.snapshot.approvals:
            return self._blocked("there is no approval to deliver")
        approved = job.snapshot.approvals[-1].head_sha
        current = await self.git.resolve(repository, branch)
        if current != approved:
            return StageResult(
                outcome=StageOutcome.CHANGES_NEEDED,
                summary="the branch moved after the approval",
                head_sha=current,
            )
        issue = job.snapshot.task.issue
        # A local task ends here, with the branch; only an issue is published.
        if issue is not None and job.profile.github == issue.repository:
            return await self.publisher.publish(
                job.snapshot,
                repository=repository,
                github=issue.repository,
                base=job.profile.base_branch,
                head_sha=approved,
            )
        return StageResult(
            outcome=StageOutcome.PASSED,
            summary=f"Approved change is on branch {branch} at {approved}",
        )

    def _toolbox(
        self,
        names: tuple[str, ...],
        job: StageJob,
        workspace: Workspace,
        base: str,
    ) -> Toolbox:
        tools: tuple[Tool[Any], ...] = (
            ReadFile(workspace),
            SearchCode(workspace, self.git),
            ApplyPatch(workspace),
            GetDiff(workspace, self.git, base),
            RunCheck(workspace, self.docker, job.profile.checks),
        )
        if job.advisor is not None:
            tools = (*tools, AskAdvisor(job.advisor, ASK_LIMIT))
        allowed = tuple(tool for tool in tools if tool.name in names)
        return Toolbox(allowed, job.hooks.on_tool)

    @asynccontextmanager
    async def _worktree(self, job: StageJob, revision: str) -> AsyncIterator[Workspace]:
        # Its own directory per attempt, so a stale worker edits only its own files.
        path = self.worktree_root / str(job.snapshot.run_id) / uuid4().hex[:12]
        await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
        await self.git.add_worktree(job.profile.path, path, revision)
        try:
            yield Workspace(path, job.profile.protected_paths)
        finally:
            # A leftover is harmless, so cleanup never hides the stage's own error.
            with contextlib.suppress(GitClientError):
                await self.git.remove_worktree(job.profile.path, path)
            await asyncio.to_thread(shutil.rmtree, path, ignore_errors=True)

    async def _context(
        self, job: StageJob, workspace: Workspace, *, diff: str = ""
    ) -> str:
        snapshot = job.snapshot
        sections = {
            "Task": f"{snapshot.task.title}\n\n{snapshot.task.description}",
            "Acceptance criteria": "\n".join(snapshot.task.acceptance_criteria),
            "Repository rules (AGENTS.md)": await asyncio.to_thread(
                self._rules, workspace
            ),
            "Registered checks": ", ".join(check.id for check in job.profile.checks),
            "Protected paths": ", ".join(job.profile.protected_paths),
            "Plan": "\n".join(snapshot.plan),
            "Feedback to address": snapshot.feedback,
            "Handoff": HandoffPackage.brief(snapshot) if snapshot.handoffs else "",
        }
        if diff:
            sections["Diff under review"] = diff[:MAX_CONTEXT_DIFF_CHARS]
            sections["Check results"] = json.dumps(
                [c.model_dump(mode="json") for c in snapshot.checks], indent=1
            )
        return "\n\n".join(
            f"## {name}\n{text}" for name, text in sections.items() if text.strip()
        )

    @staticmethod
    def _rules(workspace: Workspace) -> str:
        try:
            return TextFile(workspace.resolve("AGENTS.md")).read()
        except ToolError:
            return ""

    @staticmethod
    def _refs(job: StageJob) -> tuple[Path, str, str, str]:
        snapshot = job.snapshot
        if not (snapshot.branch and snapshot.base_sha and snapshot.head_sha):
            raise GitClientError("the snapshot has no branch yet")
        return job.profile.path, snapshot.branch, snapshot.base_sha, snapshot.head_sha

    @staticmethod
    def _blocked(reason: str, after: StageResult | None = None) -> StageResult:
        result = StageResult(outcome=StageOutcome.BLOCKED, summary=reason)
        return (
            result
            if after is None
            else result.model_copy(update={"usage": after.usage})
        )
