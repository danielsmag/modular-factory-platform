"""A bundle's files: what its folder holds, listed for the dashboard's file tree and read one at a time.

Only the bundle's own folder is ever read. A path that leaves it, or goes through a link that does, is refused.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Final

from mfactory_core.bundles.model import Bundle

MAX_FILES: Final = 500
"""The most files listed for one bundle, so a folder of vendored code cannot swamp the page."""
MAX_BYTES: Final = 512 * 1024
"""The largest file that is served."""
SKIPPED: Final = frozenset({"__pycache__", "node_modules"})


@dataclass(frozen=True, slots=True)
class BundleFile:
    path: str
    """Relative to the bundle's folder, with ``/`` separators."""
    size: int


def bundle_folder(bundle: Bundle) -> Path:
    """The bundle's folder: the one its ``bundle.yaml`` is in."""
    return (bundle.home / bundle.file).parent


def list_files(bundle: Bundle) -> list[BundleFile]:
    """Every file under the bundle's folder, sorted by path. Hidden entries, caches and links are left out."""
    root: Path = bundle_folder(bundle).resolve()
    found: list[BundleFile] = []
    for path in sorted(root.rglob("*")):
        relative: Path = path.relative_to(root)
        if path.is_symlink() or not path.is_file():
            continue
        if any(part.startswith(".") or part in SKIPPED for part in relative.parts):
            continue
        found.append(BundleFile(path=relative.as_posix(), size=path.stat().st_size))
        if len(found) >= MAX_FILES:
            break
    return found


def read_file(bundle: Bundle, relative: str) -> bytes | None:
    """The file's bytes, or None when it is not a regular file inside the bundle's folder or is too large to show."""
    root: Path = bundle_folder(bundle).resolve()
    try:
        path: Path = (root / relative).resolve()
    except (OSError, ValueError):
        return None
    if not path.is_relative_to(root) or not path.is_file():
        return None
    if any(part.startswith(".") or part in SKIPPED for part in path.relative_to(root).parts):
        return None
    if path.stat().st_size > MAX_BYTES:
        return None
    return path.read_bytes()
