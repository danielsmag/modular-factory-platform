"""Runs one Python file in its own process and prints what it declares as JSON.

User files never import this: the platform does. It lives in the SDK, as Airflow 3's task runner
does, so the process that runs a user's file needs the SDK and nothing of the platform.

Core's ``SubprocessRunner`` starts it as ``python -I -m mfactory.sdk.runner KIND FILE ROOT...``,
with no inherited environment. KIND (``pipes`` or ``projects``) picks the module whose
``collecting()`` gathers the declarations. The ROOTs go on the import path. The output on stdout is
one JSON object: ``{"document": {...} | null, "error": str | null, "imports": [paths]}``.
``imports`` lists the files under the ROOTs that the file imported, so the caller knows when to run
it again. Anything the file prints goes to stderr, so it cannot break the output.
"""

import importlib
import json
import runpy
import sys
import traceback
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any

# Each kind of file, and the module whose ``collecting()`` gathers what it declares.
_COLLECTORS: dict[str, str] = {"pipes": "mfactory.sdk.pipes", "projects": "mfactory.sdk.projects"}


def _describe(error: BaseException, path: Path) -> str:
    """The error, with the line of the pipe file (or a file it imported) where it happened."""
    line: str = ""
    for frame in reversed(traceback.extract_tb(error.__traceback__)):
        if frame.filename == str(path):
            line = f" (line {frame.lineno})"
            break
    message: str = str(error) or type(error).__name__
    return f"{type(error).__name__}{line}: {message}" if str(error) else f"{message}{line}"


def _imports(roots: list[Path]) -> list[str]:
    found: set[str] = set()
    for module in list(sys.modules.values()):
        name: object = getattr(module, "__file__", None)
        if not isinstance(name, str):
            continue
        file: Path = Path(name).resolve()
        if any(file.is_relative_to(root) for root in roots):
            found.add(str(file))
    return sorted(found)


def collect(kind: str, path: Path) -> dict[str, Any]:
    """Run the file in this process and return what it declares, as YAML would hold it. Its errors propagate."""
    collecting: Any = importlib.import_module(_COLLECTORS[kind]).collecting
    with collecting() as registry:
        runpy.run_path(str(path), run_name=f"__mfactory_{kind}__")
        document: dict[str, Any] = registry.document()
    return document


def run(kind: str, path: Path, roots: list[Path]) -> dict[str, Any]:
    for root in reversed(roots):
        sys.path.insert(0, str(root))
    document: dict[str, Any] | None = None
    error: str | None = None
    with redirect_stdout(sys.stderr):
        try:
            document = collect(kind, path)
        except (Exception, SystemExit) as e:  # the file's own errors are what the user needs to see
            error = _describe(e, path)
    return {"document": document, "error": error, "imports": _imports(roots)}


def main(argv: list[str]) -> int:
    kind: str = argv[1]
    path: Path = Path(argv[2]).resolve()
    roots: list[Path] = [Path(arg).resolve() for arg in argv[3:]]
    json.dump(run(kind, path, roots), sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
