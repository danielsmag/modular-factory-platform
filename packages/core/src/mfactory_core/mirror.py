"""A copy of each followed repository's ``factory/`` folder, by commit, in the home's ``.cache/``.

Pipes and settings are read from files, and a Python pipe file has to run from disk, so the
platform downloads ``factory/`` through the GitHub API. A commit's copy never changes: the folder is
written beside its final place and renamed in one step, so a reader sees all of it or none. It is
downloaded again only when the branch moves; older commits' copies are then removed.
"""

import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final

from mfactory_core.github import GitHubClient, GitHubError, TreeEntry

FOLDER: Final = "factory"
MAX_FILES: Final = 500
MAX_FILE_BYTES: Final = 1_000_000
_SYMLINK_MODE: Final = "120000"


@dataclass(frozen=True, slots=True)
class Mirrored:
    root: Path
    """A folder holding ``factory/`` as it is at ``commit``. It has no ``factory/`` when the repository has none."""
    commit: str
    skipped: tuple[str, ...] = ()
    """Files left out: links, submodules, or files over the size limit."""


def _safe(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return bool(parts) and not PurePosixPath(path).is_absolute() and ".." not in parts


class RepoMirror:
    """Keeps ``cache/<owner>/<name>/<commit>/factory/`` for each repository it is asked about."""

    def __init__(self, client: GitHubClient, cache: Path, *, clock: Callable[[], float]) -> None:
        self._client = client
        self._cache = cache
        self._clock = clock
        self._checked: dict[tuple[str, str | None], tuple[float, Mirrored]] = {}

    def get(self, repo: str, branch: str | None, *, max_age: float) -> Mirrored:
        """The copy at the branch's tip. GitHub is asked for the tip at most once per ``max_age`` seconds."""
        key: tuple[str, str | None] = (repo.lower(), branch)
        now: float = self._clock()
        last: tuple[float, Mirrored] | None = self._checked.get(key)
        if last is not None and now - last[0] < max_age and last[1].root.is_dir():
            return last[1]
        commit: str = self._client.head(repo, branch)
        if last is not None and last[1].commit == commit and last[1].root.is_dir():
            mirrored: Mirrored = last[1]
        else:
            mirrored = self._download(repo, commit)
        self._checked[key] = (now, mirrored)
        return mirrored

    def _download(self, repo: str, commit: str) -> Mirrored:
        base: Path = self._cache / repo.lower()
        target: Path = base / commit
        if target.is_dir():
            return Mirrored(target, commit)
        entries: list[TreeEntry] | None = self._client.folder(repo, commit, FOLDER)
        files: list[TreeEntry] = [e for e in entries or [] if e.type != "tree"]
        if len(files) > MAX_FILES:
            raise GitHubError(f"{repo}: {FOLDER}/ has {len(files)} files; the platform reads at most {MAX_FILES}")
        base.mkdir(parents=True, exist_ok=True)
        skipped: list[str] = []
        staging: Path = Path(tempfile.mkdtemp(prefix=f".{commit}.", dir=base))
        try:
            for entry in files:
                if entry.type != "blob" or entry.mode == _SYMLINK_MODE or not _safe(entry.path):
                    skipped.append(f"{FOLDER}/{entry.path}")
                    continue
                if entry.size is not None and entry.size > MAX_FILE_BYTES:
                    skipped.append(f"{FOLDER}/{entry.path}")
                    continue
                out: Path = staging / FOLDER / entry.path
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(self._client.blob(repo, entry.sha))
            staging.rename(target)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        for old in base.iterdir():
            if old != target and not old.name.startswith("."):
                shutil.rmtree(old, ignore_errors=True)
        return Mirrored(target, commit, tuple(skipped))
