"""Pipe files in Python. Each file runs in its own process, with no environment and a time limit.

Loading a Python pipe file runs it, so the reader keeps it away from the caller's process (plan D8):
a crash, a hang, or output on stdout breaks only that file, and the file cannot read the caller's
secrets. Results are cached by the content of the file and of every file it imported from the
import roots, so a file runs again only when it or a helper changes.

Pipe files must come from the base branch in the main checkout, never from a job's worktree.
"""

import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from mfactory_core.pipes.model import PipeFile
from mfactory_core.pipes.schema import check

DEFAULT_TIMEOUT_SECONDS = 10.0
# Only what an interpreter needs to start on each platform. Nothing else is inherited.
_KEPT_ENVIRONMENT: tuple[str, ...] = ("SYSTEMROOT",)


@dataclass(frozen=True, slots=True)
class RunResult:
    document: object = None
    error: str | None = None
    imports: tuple[Path, ...] = ()
    cacheable: bool = True
    """False when the run was stopped for time: a slow machine is no reason to keep the failure."""


class PipeFileRunner(Protocol):
    """Runs one Python pipe file and returns what it declared."""

    def run(self, path: Path, roots: Sequence[Path], timeout: float) -> RunResult: ...


class SubprocessRunner:
    """Runs a pipe file with ``python -I`` in a fresh process: no environment, no user site, a time limit."""

    def __init__(self, python: str = sys.executable) -> None:
        self._python = python

    def run(self, path: Path, roots: Sequence[Path], timeout: float) -> RunResult:
        command: list[str] = [self._python, "-I", "-X", "utf8", "-m", "mfactory_core.pipes._runner", str(path)]
        command += [str(root) for root in roots]
        environment: dict[str, str] = {key: os.environ[key] for key in _KEPT_ENVIRONMENT if key in os.environ}
        try:
            done = subprocess.run(  # noqa: S603 - our own interpreter and module, the file is an argument
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=timeout,
                env=environment,
                cwd=roots[0] if roots else path.parent,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return RunResult(error=f"took longer than {timeout:g}s to load, so it was stopped", cacheable=False)
        try:
            output: Any = json.loads(done.stdout)
        except json.JSONDecodeError:
            last: str = (done.stderr.strip().splitlines() or [f"exit code {done.returncode}"])[-1]
            return RunResult(error=f"could not be loaded: {last}")
        return RunResult(
            document=output.get("document"),
            error=output.get("error"),
            imports=tuple(Path(p) for p in output.get("imports", [])),
        )


def _hash(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


@dataclass(frozen=True, slots=True)
class _Cached:
    hashes: Mapping[Path, str | None]
    result: RunResult


class PythonReader:
    """Reads one Python pipe file through a ``PipeFileRunner``, caching by content."""

    def __init__(
        self,
        import_roots: Sequence[Path] = (),
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        runner: PipeFileRunner | None = None,
    ) -> None:
        self._roots: tuple[Path, ...] = tuple(root.resolve() for root in import_roots)
        self._timeout = timeout
        self._runner: PipeFileRunner = runner or SubprocessRunner()
        self._cache: dict[Path, _Cached] = {}

    def read(self, path: Path, label: str) -> PipeFile:
        result: RunResult = self._result(path.resolve())
        if result.error is not None:
            return PipeFile(label, "python", errors=(f"{label}: {result.error}",))
        return check(result.document, label, "python")

    def _result(self, path: Path) -> RunResult:
        cached: _Cached | None = self._cache.get(path)
        if cached is not None and all(_hash(file) == digest for file, digest in cached.hashes.items()):
            return cached.result
        before: str | None = _hash(path)
        result: RunResult = self._runner.run(path, self._roots, self._timeout)
        hashes: dict[Path, str | None] = {path: before} | {file: _hash(file) for file in result.imports}
        if result.cacheable:
            self._cache[path] = _Cached(hashes, result)
        return result
