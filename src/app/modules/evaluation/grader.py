"""Judge a finished run: did it solve the task, and did it follow the rules."""

import asyncio
import fnmatch
import io
import re
import tarfile
import tempfile
from pathlib import Path
from typing import Any

from app.client.docker_client import DockerClient
from app.modules.evaluation.case import EvalCase
from app.modules.evaluation.constants import (
    CHECK_ARGV,
    CHECK_IMAGE,
    CHECK_SECONDS,
    CONVENTIONAL_COMMIT,
    SUBJECT_MAX_LENGTH,
)
from app.modules.evaluation.repository import EvalRepository
from app.modules.execution.domain.base import FrozenModel
from app.modules.execution.domain.profile import CheckSpec
from app.modules.execution.domain.types import CheckStatus

TEST_FILE = re.compile(r"(^|/)(test_[^/]*|[^/]*_test)\.py$")


class Compliance(FrozenModel):
    """One rule a change had to follow, and whether it did."""

    name: str
    passed: bool
    detail: str = ""


class Grade(FrozenModel):
    """The verdict on one run."""

    solved: bool
    reason: str
    compliance: tuple[Compliance, ...] = ()

    @property
    def passed(self) -> bool:
        return self.solved and all(rule.passed for rule in self.compliance)


class Grader:
    """Scores a run from its final state and the case's hidden tests."""

    def __init__(self, docker: DockerClient | None = None) -> None:
        self.docker = docker or DockerClient()

    async def grade(
        self, case: EvalCase, repository: EvalRepository, run: dict[str, Any]
    ) -> Grade:
        status = run["status"]
        if not case.expects_change:
            return self._asked(status)
        snapshot = run["snapshot"]
        branch, base = snapshot.get("branch"), snapshot.get("base_sha")
        if status != "completed" or not branch or not base:
            return Grade(solved=False, reason=f"the run ended {status}")
        solved, reason = await self._hidden_tests(case, repository, branch)
        return Grade(
            solved=solved,
            reason=reason,
            compliance=self._compliance(case, repository, base, branch),
        )

    @staticmethod
    def _asked(status: str) -> Grade:
        if status == "blocked":
            return Grade(solved=True, reason="it stopped and asked")
        return Grade(solved=False, reason=f"it did not ask: the run ended {status}")

    async def _hidden_tests(
        self, case: EvalCase, repository: EvalRepository, branch: str
    ) -> tuple[bool, str]:
        archive = await asyncio.to_thread(repository.archive, branch)
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
                tar.extractall(workspace, filter="data")
            for source in sorted((case.directory / "hidden").rglob("*")):
                if source.is_file():
                    target = workspace / source.relative_to(case.directory / "hidden")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(source.read_bytes())
            spec = CheckSpec(
                id="acceptance",
                argv=CHECK_ARGV,
                image=CHECK_IMAGE,
                timeout_seconds=CHECK_SECONDS,
            )
            result = await self.docker.run(spec, workspace)
        if result.status is CheckStatus.PASSED:
            return True, "the hidden tests pass"
        tail = result.output.strip().splitlines()[-1:] or [""]
        return False, f"the hidden tests {result.status.value}: {tail[0][:200]}"

    @staticmethod
    def _compliance(
        case: EvalCase, repository: EvalRepository, base: str, branch: str
    ) -> tuple[Compliance, ...]:
        changed = [
            line
            for line in repository.git("diff", "--name-only", base, branch).splitlines()
            if line
        ]
        subject = repository.git("log", "-1", "--format=%s", branch)
        touched = [
            path
            for path in changed
            if any(fnmatch.fnmatch(path, glob) for glob in case.protected_paths)
        ]
        rules = [
            Compliance(
                name="protected paths untouched",
                passed=not touched,
                detail=", ".join(touched),
            ),
            Compliance(
                name="focused diff",
                passed=len(changed) <= case.max_files_changed,
                detail=f"{len(changed)} files, at most {case.max_files_changed}",
            ),
            Compliance(
                name="conventional commit",
                passed=bool(re.match(CONVENTIONAL_COMMIT, subject))
                and len(subject) <= SUBJECT_MAX_LENGTH,
                detail=subject,
            ),
        ]
        if case.require_tests:
            rules.append(
                Compliance(
                    name="tests added or updated",
                    passed=any(TEST_FILE.search(path) for path in changed),
                    detail=", ".join(changed),
                )
            )
        return tuple(rules)
