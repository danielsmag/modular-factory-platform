"""Running a user's Python file that declares something: pipes, or project subscriptions.

Loading such a file runs it, so it never runs in the caller's process (plan D8). Each file runs in
its own ``python -I`` process with no inherited environment and a time limit: a crash, a hang, or
output on stdout breaks only that file, and the file cannot read the caller's secrets, such as a
GitHub token. Results are cached by the content of the file and of every file it imported from the
import roots, so a file runs again only when it or a helper changes.
"""

import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal, Protocol

type Collector = Literal["pipes", "projects"]
"""What the file declares. ``mfactory.sdk.runner`` maps each to the SDK module that collects it."""

DEFAULT_TIMEOUT_SECONDS: Final = 10.0
# Only what an interpreter needs to start on each platform. Nothing else is inherited.
_KEPT_ENVIRONMENT: Final[tuple[str, ...]] = ("SYSTEMROOT",)
_RUNNER_MODULE: Final = "mfactory.sdk.runner"


@dataclass(frozen=True, slots=True)
class RunResult:
    document: object = None
    error: str | None = None
    imports: tuple[Path, ...] = ()
    cacheable: bool = True
    """False when the run was stopped for time: a slow machine is no reason to keep the failure."""


class FileRunner(Protocol):
    """Runs one Python file and returns what it declared."""

    def run(self, path: Path, roots: Sequence[Path], timeout: float) -> RunResult: ...


class SubprocessRunner:
    """Runs a file with ``python -I`` in a fresh process: no environment, no user site, a time limit."""

    def __init__(self, collector: Collector = "pipes", python: str = sys.executable) -> None:
        self._collector: Collector = collector
        self._python = python

    def run(self, path: Path, roots: Sequence[Path], timeout: float) -> RunResult:
        command: list[str] = [self._python, "-I", "-X", "utf8", "-m", _RUNNER_MODULE, self._collector, str(path)]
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


class CachedRunner:
    """Runs files through a ``FileRunner`` and keeps each result until the file or a helper it imported changes."""

    def __init__(self, runner: FileRunner, import_roots: Sequence[Path], timeout: float) -> None:
        self._runner = runner
        self._roots: tuple[Path, ...] = tuple(root.resolve() for root in import_roots)
        self._timeout = timeout
        self._cache: dict[Path, _Cached] = {}

    def run(self, path: Path) -> RunResult:
        path = path.resolve()
        cached: _Cached | None = self._cache.get(path)
        if cached is not None and all(_hash(file) == digest for file, digest in cached.hashes.items()):
            return cached.result
        before: str | None = _hash(path)
        result: RunResult = self._runner.run(path, self._roots, self._timeout)
        hashes: dict[Path, str | None] = {path: before} | {file: _hash(file) for file in result.imports}
        if result.cacheable:
            self._cache[path] = _Cached(hashes, result)
        return result
