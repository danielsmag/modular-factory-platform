"""The files in a project's ``factory/`` folder, as the dashboard lists them and shows their text.

The folder is the root the pipes come from, so the Pipelines view shows it as a file tree. Only
files this module lists can be read: a path is looked up in the list, never joined onto the root,
so nothing outside the folder is ever served. Links, caches and personal settings are left out.
"""

import fnmatch
import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final

from mfactory_core.mirror import FOLDER, MAX_FILE_BYTES, MAX_FILES

_SKIPPED_DIRS: Final = frozenset({"__pycache__", ".git", ".venv", "node_modules"})
# factory.local.toml holds personal settings and stays out of git, so it stays off the page too.
_PRIVATE: Final = ("*.local.toml", ".env", ".env.*", "*.pyc")


@dataclass(frozen=True, slots=True)
class FactoryFile:
    path: str
    """From the project's root, such as ``factory/pipes/hotfix.yaml``."""
    size: int


def list_factory_files(root: Path) -> list[FactoryFile]:
    """Every file under ``root/factory/`` the page may show, sorted by path; at most ``MAX_FILES``."""
    folder: Path = root / FOLDER
    if not folder.is_dir() or folder.is_symlink():
        return []
    found: list[FactoryFile] = []
    # os.walk does not follow linked folders, and linked files are skipped below.
    for current, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in _SKIPPED_DIRS)
        for name in names:
            file: Path = Path(current) / name
            if file.is_symlink() or not file.is_file() or any(fnmatch.fnmatch(name, p) for p in _PRIVATE):
                continue
            size: int = file.stat().st_size
            if size <= MAX_FILE_BYTES:
                found.append(FactoryFile(PurePosixPath(file.relative_to(root)).as_posix(), size))
    found.sort(key=lambda f: f.path)
    return found[:MAX_FILES]


def read_factory_file(root: Path, path: str) -> bytes | None:
    """The bytes of ``path`` when it is one of ``list_factory_files(root)``, else None."""
    if path not in {f.path for f in list_factory_files(root)}:
        return None
    return (root / path).read_bytes()
