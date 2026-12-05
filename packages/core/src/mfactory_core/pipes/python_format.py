"""Pipe files in Python. Each file runs in its own process, with no environment and a time limit.

How a file runs, and why, is in ``mfactory_core.python_files`` (plan D8). Pipe files must come from
the base branch in the main checkout, never from a job's worktree.
"""

from collections.abc import Sequence
from pathlib import Path

from mfactory_core.pipes.model import PipeFile
from mfactory_core.pipes.schema import check
from mfactory_core.python_files import (
    DEFAULT_TIMEOUT_SECONDS,
    CachedRunner,
    FileRunner,
    RunResult,
    SubprocessRunner,
)

__all__ = ["DEFAULT_TIMEOUT_SECONDS", "PipeFileRunner", "PythonReader", "RunResult", "SubprocessRunner"]

type PipeFileRunner = FileRunner


class PythonReader:
    """Reads one Python pipe file through a ``FileRunner``, caching by content."""

    def __init__(
        self,
        import_roots: Sequence[Path] = (),
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        runner: FileRunner | None = None,
    ) -> None:
        self._runner = CachedRunner(runner or SubprocessRunner("pipes"), import_roots, timeout)

    def read(self, path: Path, label: str) -> PipeFile:
        result: RunResult = self._runner.run(path)
        if result.error is not None:
            return PipeFile(label, "python", errors=(f"{label}: {result.error}",))
        return check(result.document, label, "python")
