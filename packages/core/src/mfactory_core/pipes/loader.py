"""Finding a project's pipe files, as Airflow finds DAGs in its folder.

Every ``*.yaml``, ``*.yml`` and ``*.py`` directly in the pipes folder (``factory/pipes/`` unless a
setting moves it) is a pipe file. A name that starts with ``_`` or ``.`` is skipped, so helpers can
sit next to the pipes. Each file goes to the reader for its suffix; a broken file is reported and
the others still load.

Load from the base branch in the main checkout, never from a job's worktree: agents edit the
worktree, and a pipe file in Python is code.
"""

from collections.abc import Mapping, Sequence
from importlib.resources import as_file, files
from pathlib import Path
from typing import Protocol

from mfactory_core.pipes.model import BUILTIN_FILE_LABEL, PipeFile, PipeSet
from mfactory_core.pipes.python_format import DEFAULT_TIMEOUT_SECONDS, PythonReader
from mfactory_core.pipes.resolve import resolve
from mfactory_core.pipes.yaml_format import YamlReader

DEFAULT_FOLDER = "factory/pipes"  # from the repository root


class PipeReader(Protocol):
    """Reads one pipe file of one format."""

    def read(self, path: Path, label: str) -> PipeFile: ...


def pipe_files(folder: Path, suffixes: tuple[str, ...]) -> list[Path]:
    """The pipe files directly in ``folder``, in name order. Not recursive."""
    if not folder.is_dir():
        return []
    return sorted(
        path
        for path in folder.iterdir()
        if path.is_file() and path.suffix in suffixes and not path.name.startswith(("_", "."))
    )


class PipeLoader:
    """Reads a pipes folder with one reader per suffix, then resolves every pipe."""

    def __init__(self, readers: Mapping[str, PipeReader], builtin_reader: PipeReader | None = None) -> None:
        self._readers = readers
        self._builtin_reader: PipeReader = builtin_reader or YamlReader()

    def read(self, folder: Path, repo: Path) -> list[PipeFile]:
        """Every file in ``folder``, each named by its path from ``repo``."""
        found: list[PipeFile] = []
        for path in pipe_files(folder, tuple(self._readers)):
            label: str = path.relative_to(repo).as_posix() if path.is_relative_to(repo) else str(path)
            found.append(self._readers[path.suffix].read(path, label))
        return found

    def load(self, folder: Path, repo: Path, inherited: Sequence[PipeFile] = ()) -> PipeSet:
        """Every pipe in ``folder``, and the project's bundle's pipes in ``inherited`` (see ``resolve``)."""
        return resolve(self._builtin(), self.read(folder, repo), inherited)

    def _builtin(self) -> PipeFile:
        resource = files("mfactory_core.pipes").joinpath("builtin/default.yaml")
        with as_file(resource) as path:
            return self._builtin_reader.read(path, BUILTIN_FILE_LABEL)


def build_loader(folder: Path, *, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> PipeLoader:
    """The usual loader for one pipes folder: YAML, and Python with ``factory/`` and the folder importable."""
    yaml_reader = YamlReader()
    python_reader = PythonReader((folder.parent, folder), timeout=timeout)
    return PipeLoader({".yaml": yaml_reader, ".yml": yaml_reader, ".py": python_reader}, yaml_reader)


def load_pipes(repo: Path, folder: str = DEFAULT_FOLDER, *, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> PipeSet:
    """Every pipe of the project at ``repo`` (the main checkout, never a job's worktree)."""
    root: Path = Path(repo).resolve()
    pipes_folder: Path = root / folder
    return build_loader(pipes_folder, timeout=timeout).load(pipes_folder, root)
