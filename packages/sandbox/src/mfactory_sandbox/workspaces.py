"""Workspaces: a repository's files, and a place to run its code.

On disk, under the root::

    .meta/<id>.json        who the workspace belongs to and how long it lives (root only)
    .meta/<id>.base        the files as they were uploaded: what changes are measured against (root only)
    <id>/repo/             the repository's files: what the API reads and writes, and where commands start
    <id>/home/             ``HOME`` and ``TMPDIR`` of commands, so caches never show up as changes

When the sandbox runs as root, each workspace gets a Unix user of its own, a number from a range with no entry in
``/etc/passwd``, who owns ``repo/`` and ``home/`` (mode 700) and runs its commands. Another workspace's files are then
unreadable to it, and so is everything of the sandbox's. Run by anyone else (the tests, a laptop) every workspace
belongs to that one user, and commands run without limits.

Files are read and written one path component at a time, each opened with ``O_NOFOLLOW`` from the folder before it,
so a symlink that a command left behind can send neither a read nor a write outside the workspace, even if it
appears between two requests.
"""

import contextlib
import dataclasses
import errno
import gzip
import hashlib
import json
import logging
import os
import re
import shutil
import signal
import stat
import subprocess
import tarfile
import threading
import time
import zlib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO, Final

from mfactory_sandbox.errors import BadRequestError, NotFoundError, SandboxError, TooLargeError
from mfactory_sandbox.ignore import IgnoreRules

log = logging.getLogger("mfactory.sandbox")

MAX_FILE_BYTES: Final = 64 * 1024 * 1024
"""The largest file the API reads or writes."""
MAX_ARCHIVE_FILES: Final = 200_000
MAX_ARCHIVE_BYTES: Final = 2 * 1024**3
"""What a repository's archive may unpack to: a guard against an archive that is made to be huge."""
FIRST_UID: Final = 100_000
UID_COUNT: Final = 60_000
PATH_ENV: Final = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
_DIRECTORY: Final = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_NAME: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


@dataclass(frozen=True, slots=True)
class Entry:
    """A file of the repository: its path, its git mode, and its git blob id."""

    path: str
    mode: str
    """``100644``, ``100755``, or ``120000`` for a symlink."""
    sha: str


@dataclass(frozen=True, slots=True)
class RunResult:
    exit_code: int | None
    """None when the command ran out of time. A command killed by a signal gives 128 plus its number, as a shell."""
    timed_out: bool
    output: str
    """The end of what the command wrote to its output and error, as long as asked for."""
    truncated: bool
    """The command wrote more than ``output`` holds: its start was dropped."""


@dataclass(frozen=True, slots=True)
class Limits:
    """What one command may use, when commands run as the workspace's user. Memory is address space."""

    memory_bytes: int = 4 * 1024**3
    processes: int = 4096
    file_bytes: int = 1024**3


@dataclass(frozen=True, slots=True)
class _Info:
    uid: int | None
    """The workspace's Unix user, or None when every workspace belongs to the one user running the sandbox."""
    hours: float


class _Tail:
    """The last ``limit`` bytes fed to it."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self.data = bytearray()
        self.truncated = False

    def feed(self, chunk: bytes) -> None:
        self.data += chunk
        if len(self.data) > self._limit:
            del self.data[: len(self.data) - self._limit]
            self.truncated = True


class Workspaces:
    """The workspaces under ``root``. ``isolate`` says each gets a Unix user of its own: on when running as root."""

    def __init__(
        self,
        root: Path,
        *,
        isolate: bool,
        limits: Limits | None = None,
        clock: Callable[[], float] = time.time,
        proxy: str | None = None,
    ) -> None:
        if isolate and shutil.which("prlimit") is None:
            raise SandboxError("prlimit (util-linux) is not installed: commands could not be limited")
        self._root = root
        self._isolate = isolate
        self._limits: Limits = limits or Limits()
        self._clock = clock
        self._proxy_env: dict[str, str] = {} if proxy is None else _proxy_env(proxy)
        self._registering = threading.Lock()

    # ---- making and removing ----

    def create(self, workspace: str, archive: BinaryIO, hours: float) -> None:
        """Make ``workspace`` from a ``.tar.gz`` of a repository, replacing one of that name.

        The archive's top folder is dropped, as GitHub's tarballs have one.
        """
        _check_name(workspace)
        self.delete(workspace)
        uid: int | None = self._register(workspace, hours)
        folder: Path = self._folder(workspace)
        try:
            folder.mkdir()
            folder.chmod(0o711 if self._isolate else 0o700)  # a Unix user passes through it to its own folders
            repo, home = folder / "repo", folder / "home"
            for part in (repo, home, home / "tmp"):
                part.mkdir(mode=0o700)
            _extract(archive, repo)
            if uid is not None:
                _give(repo, uid)
                _give(home, uid)
            uploaded: list[dict[str, str]] = [dataclasses.asdict(entry) for entry in scan(repo)]
            self._base_file(workspace).write_text(json.dumps(uploaded), encoding="utf-8")
        except BaseException:
            self.delete(workspace)
            raise

    def delete(self, workspace: str) -> None:
        """Remove ``workspace``, and every process of its user. Nothing happens when there is none."""
        _check_name(workspace)
        info: _Info | None = self._find(workspace)
        if info is not None and info.uid is not None:
            _kill_everything_of(info.uid)
        folder: Path = self._folder(workspace)
        if folder.exists():
            shutil.rmtree(folder, onexc=_make_writable)
        if folder.exists():
            raise SandboxError(f"cannot remove {workspace}")  # its meta stays, so the janitor tries again
        self._base_file(workspace).unlink(missing_ok=True)
        self._meta_file(workspace).unlink(missing_ok=True)

    def sweep(self) -> list[str]:
        """Remove the workspaces nobody has used for as long as they were made to last. Returns their names."""
        removed: list[str] = []
        for path in sorted((self._root / ".meta").glob("*.json")):
            name: str = path.name.removesuffix(".json")
            try:
                info: _Info | None = self._find(name)
                if info is not None and self._clock() - path.stat().st_mtime > info.hours * 3600:
                    self.delete(name)
                    removed.append(name)
            except (SandboxError, OSError, ValueError, KeyError) as e:
                log.warning("cannot sweep %s: %s", name, e)
        return removed

    # ---- the files ----

    def tree(self, workspace: str, *, base: bool = False) -> list[Entry]:
        """The files now, or with ``base``, as they were when the workspace was made."""
        self._info(workspace)
        if base:
            return [Entry(**item) for item in json.loads(self._base_file(workspace).read_text(encoding="utf-8"))]
        return scan(self._folder(workspace) / "repo")

    def read(self, workspace: str, path: str) -> bytes:
        """A file's bytes, or a symlink's target."""
        *folders, name = _parts(path)
        info: _Info = self._info(workspace)
        with _Folder(self._repo_fd(workspace), folders, create=False, owner=info.uid) as fd:
            try:
                status: os.stat_result = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                raise NotFoundError(f"{path}: no such file") from None
            if stat.S_ISLNK(status.st_mode):
                return os.fsencode(os.readlink(name, dir_fd=fd))
            if not stat.S_ISREG(status.st_mode):
                raise BadRequestError(f"{path} is not a file")
            if status.st_size > MAX_FILE_BYTES:
                raise TooLargeError(f"{path} is larger than {MAX_FILE_BYTES // 1024**2} MiB")
            with os.fdopen(_open(name, os.O_RDONLY, fd), "rb") as file:
                return file.read()

    def write(self, workspace: str, path: str, data: bytes) -> None:
        """Make or replace a file, and the folders above it. A symlink at ``path`` is replaced, not followed."""
        *folders, name = _parts(path)
        info: _Info = self._info(workspace)
        with _Folder(self._repo_fd(workspace), folders, create=True, owner=info.uid) as fd:
            status: os.stat_result | None = None
            with contextlib.suppress(FileNotFoundError):
                status = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if status is not None and stat.S_ISLNK(status.st_mode):
                os.unlink(name, dir_fd=fd)
                status = None
            elif status is not None and not stat.S_ISREG(status.st_mode):
                raise BadRequestError(f"{path} is not a file")
            file_fd: int = _open(name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, fd)
            with os.fdopen(file_fd, "wb") as file:
                if status is None and info.uid is not None:
                    os.fchown(file_fd, info.uid, info.uid)
                file.write(data)

    def remove(self, workspace: str, path: str) -> None:
        """Delete a file, or a symlink without following it. A folder is refused."""
        *folders, name = _parts(path)
        info: _Info = self._info(workspace)
        with _Folder(self._repo_fd(workspace), folders, create=False, owner=info.uid) as fd:
            try:
                status: os.stat_result = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                raise NotFoundError(f"{path}: no such file") from None
            if stat.S_ISDIR(status.st_mode):
                raise BadRequestError(f"{path} is a folder: only files are deleted")
            os.unlink(name, dir_fd=fd)

    # ---- commands ----

    def run(self, workspace: str, argv: Sequence[str], timeout: float, output_kb: int) -> RunResult:
        """Run ``argv`` in the repository as the workspace's user, for at most ``timeout`` seconds."""
        info: _Info = self._info(workspace)
        folder: Path = self._folder(workspace)
        options: dict[str, Any] = {
            "cwd": folder / "repo",
            "env": {
                "HOME": str(folder / "home"),
                "TMPDIR": str(folder / "home" / "tmp"),
                "PATH": PATH_ENV,
                "LANG": "C.UTF-8",
                "CI": "true",
                **self._proxy_env,
            },
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "start_new_session": True,  # its own process group, so a timeout can take the whole tree
        }
        if info.uid is not None:
            options |= {"user": info.uid, "group": info.uid, "extra_groups": []}
        try:
            process = subprocess.Popen([*self._limit_prefix(timeout), *argv], **options)  # noqa: S603
        except OSError as e:
            return RunResult(127, False, f"cannot run {argv[0]}: {e.strerror or e}", False)
        tail = _Tail(output_kb * 1024)
        reader = threading.Thread(target=_drain, args=(process, tail), daemon=True)
        reader.start()
        timed_out: bool = False
        try:
            process.wait(timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            if info.uid is not None:
                _kill_everything_of(info.uid)
            process.wait()
        reader.join(5)  # a daemon the command left behind may hold the pipe open for good: do not wait for it
        code: int = process.returncode
        exit_code: int | None = None if timed_out else (128 - code if code < 0 else code)
        return RunResult(exit_code, timed_out, bytes(tail.data).decode("utf-8", "replace"), tail.truncated)

    def _limit_prefix(self, timeout: float) -> list[str]:
        if not self._isolate:
            return []
        limits: Limits = self._limits
        return [
            "prlimit",
            f"--cpu={int(timeout) + 10}",
            f"--as={limits.memory_bytes}",
            f"--nproc={limits.processes}",
            f"--fsize={limits.file_bytes}",
            "--core=0",
            "--",
        ]

    # ---- where things are ----

    def _folder(self, workspace: str) -> Path:
        return self._root / workspace

    def _meta_file(self, workspace: str) -> Path:
        return self._root / ".meta" / f"{workspace}.json"

    def _base_file(self, workspace: str) -> Path:
        return self._root / ".meta" / f"{workspace}.base"

    def _repo_fd(self, workspace: str) -> int:
        try:
            return os.open(self._folder(workspace) / "repo", _DIRECTORY)
        except OSError:
            raise NotFoundError(f"no workspace {workspace}") from None

    def _register(self, workspace: str, hours: float) -> int | None:
        """Write the workspace's meta file, naming a Unix user that no other workspace has."""
        with self._registering:
            meta: Path = self._root / ".meta"
            meta.mkdir(parents=True, mode=0o700, exist_ok=True)
            uid: int | None = None
            if self._isolate:
                self._root.chmod(0o711)
                used: set[int | None] = {
                    info.uid for path in meta.glob("*.json") if (info := self._find(path.name.removesuffix(".json")))
                }
                uid = next((u for u in range(FIRST_UID, FIRST_UID + UID_COUNT) if u not in used), None)
                if uid is None:
                    raise SandboxError("every Unix user of the sandbox is taken: remove a workspace")
            self._meta_file(workspace).write_text(json.dumps({"uid": uid, "hours": hours}), encoding="utf-8")
            return uid

    def _find(self, workspace: str) -> _Info | None:
        try:
            raw: dict[str, Any] = json.loads(self._meta_file(workspace).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        return _Info(raw["uid"], float(raw["hours"]))

    def _info(self, workspace: str) -> _Info:
        """Who the workspace belongs to. Using it renews its time to live."""
        _check_name(workspace)
        info: _Info | None = self._find(workspace)
        if info is None:
            raise NotFoundError(f"no workspace {workspace}")
        with contextlib.suppress(FileNotFoundError):
            os.utime(self._meta_file(workspace))
        return info


# ---- reading a workspace's files ----


def scan(repo: Path) -> list[Entry]:
    """Every file under ``repo`` that git would take: not ``.git``, and not what a ``.gitignore`` names."""
    try:
        fd: int = os.open(repo, _DIRECTORY)
    except OSError:
        raise NotFoundError("the workspace has no files") from None
    found: list[Entry] = []
    try:
        _walk(fd, "", [], found)
    finally:
        os.close(fd)
    return sorted(found, key=lambda entry: entry.path)


def _walk(fd: int, prefix: str, inherited: list[tuple[str, IgnoreRules]], found: list[Entry]) -> None:
    here: IgnoreRules | None = _ignore_rules(fd)
    rules: list[tuple[str, IgnoreRules]] = [*inherited, (prefix, here)] if here else inherited
    with os.scandir(fd) as listing:
        children: list[os.DirEntry[str]] = sorted(listing, key=lambda child: child.name)
    for child in children:
        path: str = prefix + child.name
        directory: bool = child.is_dir(follow_symlinks=False)
        if child.name == ".git" or _ignored(rules, path, directory):
            continue
        try:
            path.encode()
        except UnicodeEncodeError:
            continue  # a name that is not text cannot go into a commit
        if directory:
            below: int = os.open(child.name, _DIRECTORY, dir_fd=fd)
            try:
                _walk(below, path + "/", rules, found)
            finally:
                os.close(below)
        elif (entry := _entry(fd, child.name, path)) is not None:
            found.append(entry)


def _ignore_rules(fd: int) -> IgnoreRules | None:
    try:
        status: os.stat_result = os.stat(".gitignore", dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(status.st_mode) or status.st_size > 1024 * 1024:
        return None
    with os.fdopen(_open(".gitignore", os.O_RDONLY, fd), "rb") as file:
        return IgnoreRules(file.read().decode("utf-8", "replace"))


def _ignored(rules: list[tuple[str, IgnoreRules]], path: str, directory: bool) -> bool:
    for prefix, found in reversed(rules):  # a deeper .gitignore wins over one above it
        verdict: bool | None = found.verdict(path[len(prefix) :], is_directory=directory)
        if verdict is not None:
            return verdict
    return False


def _entry(fd: int, name: str, path: str) -> Entry | None:
    status: os.stat_result = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if stat.S_ISLNK(status.st_mode):
        target: bytes = os.fsencode(os.readlink(name, dir_fd=fd))
        return Entry(path, "120000", _blob_id(len(target), [target]))
    if not stat.S_ISREG(status.st_mode):
        return None  # a socket or a pipe: git has no use for it
    mode: str = "100755" if status.st_mode & 0o100 else "100644"
    with os.fdopen(_open(name, os.O_RDONLY, fd), "rb") as file:
        return Entry(path, mode, _blob_id(status.st_size, iter(lambda: file.read(1024 * 1024), b"")))


def _blob_id(size: int, chunks: Iterable[bytes]) -> str:
    """The id git gives a blob of ``size`` bytes: the SHA-1 of a header and the bytes."""
    digest = hashlib.sha1(f"blob {size}\0".encode(), usedforsecurity=False)
    for chunk in chunks:
        digest.update(chunk)
    return digest.hexdigest()


# ---- opening paths without following links ----


def _open(name: str, flags: int, dir_fd: int) -> int:
    """Open ``name`` in a folder, never through a symlink, and never blocking on a pipe someone made there."""
    return os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o644, dir_fd=dir_fd)


class _Folder:
    """A folder of the repository, reached one component at a time from its root: ``with _Folder(...) as fd``.

    It owns ``root_fd`` and closes it, and every folder it passes through.
    """

    def __init__(self, root_fd: int, parts: Sequence[str], *, create: bool, owner: int | None) -> None:
        self._fd = root_fd
        self._parts = parts
        self._create = create
        self._owner = owner

    def __enter__(self) -> int:
        try:
            for part in self._parts:
                if self._create:
                    self._make(part)
                try:
                    below: int = os.open(part, _DIRECTORY, dir_fd=self._fd)
                except FileNotFoundError:
                    raise NotFoundError(f"no such folder: {part}") from None
                except OSError as e:
                    if e.errno in (errno.ELOOP, errno.ENOTDIR):
                        raise BadRequestError(f"{part} is not a folder (it is a symlink, or a file)") from None
                    raise
                os.close(self._fd)
                self._fd = below
        except BaseException:
            os.close(self._fd)
            raise
        return self._fd

    def __exit__(self, *exc: object) -> None:
        os.close(self._fd)

    def _make(self, part: str) -> None:
        with contextlib.suppress(FileExistsError):
            os.mkdir(part, 0o755, dir_fd=self._fd)
            if self._owner is not None:
                os.chown(part, self._owner, self._owner, dir_fd=self._fd, follow_symlinks=False)


def _parts(path: str) -> list[str]:
    """``path`` as names of folders and a file. It must stay inside: no leading slash, no ``..``."""
    pure = PurePosixPath(path)
    if not path or "\0" in path or pure.is_absolute() or ".." in pure.parts or not pure.parts:
        raise BadRequestError(f"{path!r} is not a path inside the workspace")
    return list(pure.parts)


def _check_name(workspace: str) -> None:
    if _NAME.fullmatch(workspace) is None:
        raise BadRequestError(f"{workspace!r} is not a workspace name: letters, digits, '.', '_' and '-' only")


# ---- the archive, and the users ----


def _extract(archive: BinaryIO, repo: Path) -> None:
    files: int = 0
    size: int = 0
    try:
        with tarfile.open(fileobj=archive, mode="r|gz") as tar:  # a stream: the upload is never held whole
            for member in tar:
                files, size = files + 1, size + max(member.size, 0)
                if files > MAX_ARCHIVE_FILES or size > MAX_ARCHIVE_BYTES:
                    raise TooLargeError("the archive unpacks to more files or bytes than a workspace may hold")
                tar.extract(member, repo, filter=_without_top_folder)
    except (tarfile.TarError, EOFError, zlib.error, gzip.BadGzipFile) as e:
        raise BadRequestError(f"not a usable .tar.gz: {e}") from None


def _without_top_folder(member: tarfile.TarInfo, destination: str) -> tarfile.TarInfo | None:
    """GitHub's tarball holds ``owner-repo-sha/…``. Drop that folder, then keep only what ``data`` allows.

    A member it refuses is skipped, not fatal: it is not in the workspace's base either, so it is never a change.
    """
    parts: tuple[str, ...] = PurePosixPath(member.name).parts
    if len(parts) < 2:
        return None  # the top folder itself
    changes: dict[str, str] = {"name": "/".join(parts[1:])}
    if member.islnk():
        changes["linkname"] = "/".join(PurePosixPath(member.linkname).parts[1:])
    try:
        return tarfile.data_filter(member.replace(**changes, deep=False), destination)
    except tarfile.FilterError as e:  # an absolute symlink, a link out of the repository, a device: left out
        log.warning("left out of the workspace: %s", e)
        return None


def _give(top: Path, uid: int) -> None:
    """Make ``uid`` the owner of ``top`` and everything under it."""
    os.lchown(top, uid, uid)
    for folder, names, files in os.walk(top):
        for name in (*names, *files):
            os.lchown(Path(folder) / name, uid, uid)


def _kill_everything_of(uid: int) -> None:
    """Kill every process of a workspace's user: the ones a command left running in the background too."""
    subprocess.run(  # noqa: S603
        ["/bin/sh", "-c", "kill -s KILL -- -1"],
        user=uid,
        group=uid,
        extra_groups=[],
        capture_output=True,
        check=False,
        timeout=10,
    )


def _proxy_env(url: str) -> dict[str, str]:
    """What makes pip, npm, git, curl and Node use the proxy, but not for a server a test starts on this machine."""
    names: dict[str, str] = {"HTTP_PROXY": url, "HTTPS_PROXY": url, "NO_PROXY": "localhost,127.0.0.1,::1"}
    return {**names, **{name.lower(): value for name, value in names.items()}, "NODE_USE_ENV_PROXY": "1"}


def _drain(process: subprocess.Popen[bytes], tail: _Tail) -> None:
    assert process.stdout is not None
    fd: int = process.stdout.fileno()
    while chunk := os.read(fd, 65536):
        tail.feed(chunk)


def _make_writable(function: Callable[[str], object], path: str, error: BaseException) -> None:
    """``rmtree``'s way out of a folder a command made read-only: give its owner back the rights, and retry."""
    if isinstance(error, PermissionError):
        with contextlib.suppress(OSError):
            os.chmod(os.path.dirname(path), 0o700)
            function(path)
