"""One run's worktree, and the only way tools turn a model's path into a file."""

from pathlib import Path, PurePosixPath

from app.modules.execution.tools.base import ToolError


class Workspace:
    """A worktree and the paths in it that may be read or written.

    Symbolic links are followed before checking, so none can lead outside.
    """

    def __init__(self, root: Path, protected: tuple[str, ...] = ()) -> None:
        self.root = root.resolve()
        self.protected = protected

    def resolve(self, relative: str, *, write: bool = False) -> Path:
        if "\0" in relative or Path(relative).is_absolute():
            raise ToolError("give a path relative to the repository root")
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root) or path == self.root:
            raise ToolError("the path is outside the repository")
        inside = PurePosixPath(path.relative_to(self.root).as_posix())
        # Lower case, since the file system may not tell .GIT from .git.
        lowered = PurePosixPath(str(inside).lower())
        if ".git" in lowered.parts:
            raise ToolError("git's own files are off limits")
        if write and any(
            lowered.full_match(pattern.lower()) for pattern in self.protected
        ):
            raise ToolError("the path is protected by the repository's policy")
        return path
