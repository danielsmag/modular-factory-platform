"""Runs one Python pipe file in its own process and prints its pipes as JSON.

``PythonReader`` starts it as ``python -I -m mfactory_core.pipes._runner FILE ROOT...``, with no
inherited environment. The ROOTs go on the import path. The output on stdout is one JSON object:
``{"document": {...} | null, "error": str | null, "imports": [paths]}``. ``imports`` lists the files
under the ROOTs that the pipe file imported, so the reader knows when to run it again. Anything
the file prints goes to stderr, so it cannot break the output.
"""

import json
import runpy
import sys
import traceback
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any

from mfactory_core.pipes.dsl import collecting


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


def run(path: Path, roots: list[Path]) -> dict[str, Any]:
    for root in reversed(roots):
        sys.path.insert(0, str(root))
    document: dict[str, Any] | None = None
    error: str | None = None
    with collecting() as registry, redirect_stdout(sys.stderr):
        try:
            runpy.run_path(str(path), run_name="__mfactory_pipe__")
            document = registry.document()
        except (Exception, SystemExit) as e:  # the file's own errors are what the user needs to see
            error = _describe(e, path)
    return {"document": document, "error": error, "imports": _imports(roots)}


def main(argv: list[str]) -> int:
    path: Path = Path(argv[1]).resolve()
    roots: list[Path] = [Path(arg).resolve() for arg in argv[2:]]
    json.dump(run(path, roots), sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
