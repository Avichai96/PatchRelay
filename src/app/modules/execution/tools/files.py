"""Tools that read, search, change and diff the worktree's files."""

import asyncio
from pathlib import Path

from pydantic import Field

from app.client.git_client import GitClient
from app.modules.execution.tools.base import Tool, ToolError, ToolInput
from app.modules.execution.tools.constants import MAX_FILE_BYTES
from app.modules.execution.tools.workspace import Workspace


class ReadFileInput(ToolInput):
    """Which lines of which file to read."""

    path: str
    start_line: int = Field(default=1, ge=1)
    max_lines: int = Field(default=400, ge=1, le=2000)


class ReadFile(Tool[ReadFileInput]):
    """Return part of a text file with its line numbers."""

    name = "read_file"
    description = "Read a text file of the repository, with line numbers."
    input_model = ReadFileInput

    def __init__(self, workspace: Workspace) -> None:
        self.workspace = workspace

    async def run(self, arguments: ReadFileInput) -> str:
        path = self.workspace.resolve(arguments.path)
        text = await asyncio.to_thread(TextFile(path).read)
        lines = text.splitlines()
        first = arguments.start_line - 1
        chosen = lines[first : first + arguments.max_lines]
        numbered = "\n".join(
            f"{number}\t{line}" for number, line in enumerate(chosen, first + 1)
        )
        return f"{len(lines)} lines in total\n{numbered}"

    def target(self, arguments: ReadFileInput) -> str:
        return arguments.path


class SearchCodeInput(ToolInput):
    """What to search for."""

    pattern: str = Field(min_length=1, max_length=500)


class SearchCode(Tool[SearchCodeInput]):
    """Search the repository's files with an extended regular expression."""

    name = "search_code"
    description = "Search all files for an extended regular expression."
    input_model = SearchCodeInput

    def __init__(self, workspace: Workspace, git: GitClient) -> None:
        self.workspace = workspace
        self.git = git

    async def run(self, arguments: SearchCodeInput) -> str:
        found = await self.git.grep(self.workspace.root, arguments.pattern)
        return found or "no matches"

    def target(self, arguments: SearchCodeInput) -> str:
        return arguments.pattern


class ApplyPatchInput(ToolInput):
    """One exact replacement, or the content of a new file."""

    path: str
    # Empty creates the file; otherwise it must occur exactly once.
    old_text: str = Field(max_length=MAX_FILE_BYTES)
    new_text: str = Field(max_length=MAX_FILE_BYTES)


class ApplyPatch(Tool[ApplyPatchInput]):
    """Change a file by replacing one passage, or create a new file."""

    name = "apply_patch"
    description = (
        "Replace old_text, which must occur exactly once, with new_text."
        " Use an empty old_text to create a new file."
    )
    input_model = ApplyPatchInput

    def __init__(self, workspace: Workspace) -> None:
        self.workspace = workspace

    async def run(self, arguments: ApplyPatchInput) -> str:
        path = self.workspace.resolve(arguments.path, write=True)
        await asyncio.to_thread(
            TextFile(path).replace, arguments.old_text, arguments.new_text
        )
        return f"updated {arguments.path}"

    def target(self, arguments: ApplyPatchInput) -> str:
        return arguments.path


class GetDiffInput(ToolInput):
    """No arguments: the diff is always against the run's base commit."""


class GetDiff(Tool[GetDiffInput]):
    """Show everything the run has changed since it started."""

    name = "get_diff"
    description = "Show the diff of the repository against the task's base commit."
    input_model = GetDiffInput

    def __init__(self, workspace: Workspace, git: GitClient, base_sha: str) -> None:
        self.workspace = workspace
        self.git = git
        self.base_sha = base_sha

    async def run(self, arguments: GetDiffInput) -> str:
        return await self.git.diff(self.workspace.root, self.base_sha) or "no changes"


class TextFile:
    """Blocking reads and writes of one text file, for use in a thread."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def read(self) -> str:
        try:
            if self.path.stat().st_size > MAX_FILE_BYTES:
                raise ToolError("the file is too large")
            return self.path.read_bytes().decode()
        except (OSError, UnicodeDecodeError) as error:
            raise ToolError(f"cannot read the file: {type(error).__name__}") from error

    def replace(self, old: str, new: str) -> None:
        if not old:
            if self.path.exists():
                raise ToolError("the file exists; give the old_text to replace")
            content = new
        else:
            current = self.read()
            count = current.count(old)
            if count != 1:
                raise ToolError(f"old_text occurs {count} times, not once")
            content = current.replace(old, new)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Bytes, so line endings stay exactly as the model and the file have them.
            self.path.write_bytes(content.encode())
        except OSError as error:
            raise ToolError(f"cannot write the file: {type(error).__name__}") from error
