"""Drive each case through the real worker and the real stages, then grade it."""

import asyncio
import logging
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from app.client.postgres_client import PostgresClient
from app.modules.evaluation.case import EvalCase
from app.modules.evaluation.constants import CASE_SECONDS, MAX_PASSES
from app.modules.evaluation.grader import Grade, Grader
from app.modules.evaluation.report import CaseResult, EvalReport
from app.modules.evaluation.repository import EvalRepository
from app.modules.execution.agents.skills import SkillCatalog
from app.modules.execution.domain.provider import ModelProvider
from app.modules.execution.domain.selection import ModelSelection
from app.modules.execution.domain.types import Decision
from app.modules.execution.run_service.constants import TERMINAL_STATUSES
from app.modules.execution.run_service.schema import ApprovalCreate
from app.modules.execution.run_service.service import RunService
from app.modules.execution.run_worker.catalog import CatalogLoader
from app.modules.execution.run_worker.config import RunWorkerConfig
from app.modules.execution.run_worker.constants import PROVIDER_FACTORIES
from app.modules.execution.run_worker.profiles import ProfileStore
from app.modules.execution.run_worker.registry import ProviderRegistry
from app.modules.execution.run_worker.stages import StageExecutor
from app.modules.execution.run_worker.worker import RunWorker
from app.modules.execution.task_service.schema import TaskCreate
from app.modules.execution.task_service.service import TaskService

logger = logging.getLogger(__name__)

# A blocked run waits for an owner's answer, so for an eval it is finished.
FINISHED = (*TERMINAL_STATUSES, "blocked")


class EvalRunner:
    """Runs cases one at a time against throwaway repositories.

    An eval approves its own runs: the repositories are temporary, local and never
    published. Do not point this at a real repository.
    """

    def __init__(
        self,
        postgres: PostgresClient,
        *,
        model: str,
        skills: SkillCatalog,
        grader: Grader | None = None,
        providers: Mapping[str, Callable[[], ModelProvider]] = PROVIDER_FACTORIES,
    ) -> None:
        self.postgres = postgres
        self.model = model
        self.skills = skills
        self.providers = providers
        self.grader = grader or Grader()

    async def run_all(
        self, cases: list[EvalCase], *, label: str, repeat: int = 1
    ) -> EvalReport:
        results = []
        for case in cases:
            for attempt in range(1, repeat + 1):
                result = await self.run_case(case, attempt)
                logger.info(
                    "%s#%d: %s (%s)",
                    case.id,
                    attempt,
                    "pass" if result.passed else "FAIL",
                    result.reason,
                )
                results.append(result)
        return EvalReport(
            label=label,
            model=self.model,
            skills=self.skills.versions(),
            results=tuple(results),
        )

    async def run_case(self, case: EvalCase, attempt: int = 1) -> CaseResult:
        started = time.monotonic()
        with tempfile.TemporaryDirectory() as directory:
            repository = EvalRepository(case, Path(directory))
            run_id = await self._submit(case)
            try:
                await asyncio.wait_for(
                    self._drive(case, repository, run_id), timeout=CASE_SECONDS
                )
            except TimeoutError:
                logger.warning("%s timed out after %d s", case.id, CASE_SECONDS)
            run = await self._load(run_id)
            grade = await self._grade(case, repository, run)
        usage = await self._usage(run_id)
        return CaseResult(
            case_id=case.id,
            kind=case.kind,
            attempt=attempt,
            status=run["status"],
            solved=grade.solved,
            passed=grade.passed,
            reason=grade.reason,
            compliance=grade.compliance,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost=usage.estimated_cost if usage.unpriced_calls == 0 else None,
            seconds=round(time.monotonic() - started, 1),
        )

    async def _grade(
        self, case: EvalCase, repository: EvalRepository, run: dict[str, Any]
    ) -> Grade:
        try:
            return await self.grader.grade(case, repository, run)
        except (OSError, ValueError) as error:
            return Grade(solved=False, reason=f"grading failed: {error}")

    async def _drive(
        self, case: EvalCase, repository: EvalRepository, run_id: Any
    ) -> None:
        worker = self._worker(repository)
        for _ in range(MAX_PASSES):
            claimed = await worker.run_once()
            run = await self._load(run_id)
            status = run["status"]
            if status in FINISHED:
                return
            if status == "waiting_for_approval":
                if not case.expects_change:
                    return
                await self._approve(run_id, run)
            elif not claimed:
                return

    def _worker(self, repository: EvalRepository) -> RunWorker:
        config = RunWorkerConfig(
            default_model=self.model,
            repositories_file=repository.profiles,
            worktree_root=repository.worktrees,
            skills_dir=self.skills.directory,
        )
        registry = ProviderRegistry(
            self.providers,
            CatalogLoader().load(config.models_file),
            ModelSelection.parse(self.model),
            None,
        )
        executor = StageExecutor(
            registry,
            ProfileStore(repository.profiles),
            repository.worktrees,
            skills=self.skills,
        )
        return RunWorker(self.postgres, executor, config)

    async def _submit(self, case: EvalCase) -> Any:
        task = TaskCreate(
            repository=case.id, title=case.title, description=case.description
        )
        async with self.postgres.session() as session:
            accepted, _ = await TaskService(session).submit(task)
            return accepted.run_id

    async def _load(self, run_id: Any) -> dict[str, Any]:
        async with self.postgres.session() as session:
            run = await RunService(session).get(run_id)
            return {"status": run.status, "snapshot": run.snapshot}

    async def _approve(self, run_id: Any, run: dict[str, Any]) -> None:
        request = run["snapshot"]["approval_request"]
        data = ApprovalCreate(
            request_id=request["request_id"],
            head_sha=request["head_sha"],
            decision=Decision.APPROVED,
            comment="approved by the eval runner",
        )
        async with self.postgres.session() as session:
            await RunService(session).decide(run_id, data)

    async def _usage(self, run_id: Any) -> Any:
        async with self.postgres.session() as session:
            return await RunService(session).usage(run_id)
