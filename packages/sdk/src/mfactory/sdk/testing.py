"""Test your own pipe and project files, as ``dag.test()`` does for an Airflow DAG.

    from mfactory.sdk.testing import pipes_in

    def test_every_area_gets_a_pipe():
        pipes = pipes_in("factory/pipes/areas.py")
        assert "web/" in pipes["web-change"]["steps"]["build"]["context"]

The file runs in the test's own process, so an error in it is raised with its full traceback. The
import path is the one the platform gives it: the file's folder and the folder above, so it can
import its helpers. The answer is what the file declares, as a YAML file would hold it. The
platform's schema checks are not run here: the platform runs them and its web page shows the problems.
"""

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from os import PathLike
from pathlib import Path
from typing import Any

from mfactory.sdk.runner import collect


def pipes_in(path: str | PathLike[str]) -> dict[str, dict[str, Any]]:
    """Every pipe the file builds, by name, as a YAML pipe file would declare it."""
    pipes: dict[str, dict[str, Any]] = _declared("pipes", Path(path))
    return pipes


def projects_in(path: str | PathLike[str]) -> dict[str, dict[str, Any]]:
    """Every project the file declares, by name, as a YAML subscription file would declare it."""
    projects: dict[str, dict[str, Any]] = _declared("projects", Path(path))
    return projects


def _declared(kind: str, path: Path) -> dict[str, Any]:
    path = path.resolve()
    with _import_path(path.parent.parent, path.parent):
        declared: dict[str, Any] = collect(kind, path)[kind]
    return declared


@contextmanager
def _import_path(*roots: Path) -> Iterator[None]:
    """Put ``roots`` first on the import path, then take them away with the helpers imported from them.

    Forgetting those helpers means the next test, perhaps in another folder, imports its own.
    """
    before: set[str] = set(sys.modules)
    added: list[str] = [str(root) for root in roots]
    sys.path[:0] = added
    try:
        yield
    finally:
        for entry in added:
            sys.path.remove(entry)
        for name in set(sys.modules) - before:
            file: object = getattr(sys.modules[name], "__file__", None)
            if isinstance(file, str) and any(Path(file).resolve().is_relative_to(root) for root in roots):
                del sys.modules[name]
