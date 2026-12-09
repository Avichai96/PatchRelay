"""The tool that runs a registered check, and nothing but a registered check."""

from app.client.docker_client import DockerClient
from app.modules.execution.domain.profile import CheckSpec
from app.modules.execution.tools.base import Tool, ToolError, ToolInput
from app.modules.execution.tools.workspace import Workspace


class RunCheckInput(ToolInput):
    """Which registered check to run."""

    check_id: str


class RunCheck(Tool[RunCheckInput]):
    """Run one of the repository profile's checks on the current files."""

    name = "run_check"
    input_model = RunCheckInput

    def __init__(
        self,
        workspace: Workspace,
        docker: DockerClient,
        checks: tuple[CheckSpec, ...],
    ) -> None:
        self.workspace = workspace
        self.docker = docker
        self.checks = {check.id: check for check in checks}
        known = ", ".join(self.checks) or "none"
        self.description = f"Run a registered check. Available check ids: {known}."

    async def run(self, arguments: RunCheckInput) -> str:
        check = self.checks.get(arguments.check_id)
        if check is None:
            raise ToolError("that check id is not registered")
        result = await self.docker.run(check, self.workspace.root)
        return f"{result.status} (exit {result.exit_code})\n{result.output}"

    def target(self, arguments: RunCheckInput) -> str:
        return arguments.check_id
