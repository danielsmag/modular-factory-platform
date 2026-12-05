"""Setting a project up: ``mfactory init`` writes the factory's folders and starter files.

It never overwrites a file. Run again, it adds only what is missing, so it also repairs a project
that lost a file.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path

from mfactory_core.config import LOCAL_SETTINGS_FILE, LOCAL_SETTINGS_TEMPLATE, SETTINGS_FILE, render_settings_template

STARTER_PACKAGE = "mfactory_core"
STARTER_ROOT = "starter"  # mirrors the project layout: starter/factory/pipes/... -> factory/pipes/...
GITIGNORE = "factory/.gitignore"
GITIGNORE_TEXT = f"# Personal settings stay out of git.\n{Path(LOCAL_SETTINGS_FILE).name}\n__pycache__/\n"


@dataclass(frozen=True, slots=True)
class InitResult:
    path: str
    """Relative to the project root."""
    created: bool
    """False when the file was there already and was kept as it was."""


def starter_tree(folder: Traversable, prefix: str) -> dict[str, Callable[[], str]]:
    found: dict[str, Callable[[], str]] = {}
    for item in folder.iterdir():
        if item.name == "__pycache__":
            continue
        path: str = f"{prefix}/{item.name}" if prefix else item.name
        if item.is_dir():
            found |= starter_tree(item, path)
        else:
            found[path] = item.read_text
    return found


def starter_files() -> dict[str, Callable[[], str]]:
    """Every file ``init`` writes, by path from the project root, with a function that gives its text."""
    written: dict[str, Callable[[], str]] = {
        SETTINGS_FILE: render_settings_template,
        LOCAL_SETTINGS_FILE: lambda: LOCAL_SETTINGS_TEMPLATE,
        GITIGNORE: lambda: GITIGNORE_TEXT,
    }
    return written | starter_tree(files(STARTER_PACKAGE).joinpath(STARTER_ROOT), "")


def init_project(repo: Path) -> list[InitResult]:
    """Write the starter files that are missing under ``repo``. Existing files are kept as they are."""
    return write_missing(repo, starter_files())


def write_missing(root: Path, written: Mapping[str, Callable[[], str]]) -> list[InitResult]:
    """Write each file that is missing under ``root``, in path order. Existing files are kept as they are."""
    results: list[InitResult] = []
    for relative, text in sorted(written.items()):
        target: Path = root / relative
        if target.exists():
            results.append(InitResult(relative, created=False))
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text(), encoding="utf-8")
        results.append(InitResult(relative, created=True))
    return results
