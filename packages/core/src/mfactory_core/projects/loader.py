"""Finding a home repository's subscription files, as pipes are found in ``factory/pipes/``.

Every ``*.yaml``, ``*.yml`` and ``*.py`` directly in ``projects/`` is a subscription file. A name that
starts with ``_`` or ``.`` is skipped, so helpers can sit next to them. A broken file is reported and
the others still load. A project name, or a repository, declared twice is an error naming both files.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final, Protocol

from mfactory_core.pipes.loader import pipe_files
from mfactory_core.pipes.yaml_format import YamlParseError, parse
from mfactory_core.projects.model import ProjectFile, ProjectSet, Subscription
from mfactory_core.projects.schema import check
from mfactory_core.python_files import DEFAULT_TIMEOUT_SECONDS, CachedRunner, FileRunner, RunResult, SubprocessRunner

FOLDER: Final = "projects"  # in the home repository
SUFFIXES: Final[tuple[str, ...]] = (".yaml", ".yml", ".py")
REMOVED_FOLDER: Final = "bundles"
REMOVED_NOTICE: Final = f"{REMOVED_FOLDER}/ is no longer read: move its projects to {FOLDER}/"


class ProjectReader(Protocol):
    """Reads one subscription file of one format."""

    def read(self, path: Path, label: str) -> ProjectFile: ...


class YamlProjectReader:
    def read(self, path: Path, label: str) -> ProjectFile:
        try:
            document: object = parse(path.read_text(encoding="utf-8"), label)
        except YamlParseError as e:
            return ProjectFile(label, "yaml", errors=(str(e),))
        return check(document, label, "yaml")


class PythonProjectReader:
    """Runs a Python subscription file in its own process with no environment, so it never sees a token."""

    def __init__(
        self,
        import_roots: Sequence[Path],
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        runner: FileRunner | None = None,
    ) -> None:
        self._runner = CachedRunner(runner or SubprocessRunner("projects"), import_roots, timeout)

    def read(self, path: Path, label: str) -> ProjectFile:
        result: RunResult = self._runner.run(path)
        if result.error is not None:
            return ProjectFile(label, "python", errors=(f"{label}: {result.error}",))
        return check(result.document, label, "python")


def _subscription(name: str, fields: Mapping[str, Any], file: str) -> Subscription:
    issues: Any = fields.get("issues", {})  # False, or {"label": ...}, checked by the schema
    return Subscription(
        name=name,
        repo=fields["repo"],
        file=file,
        description=fields.get("description", ""),
        branch=fields.get("branch"),
        tags=tuple(fields.get("tags", ())),
        teams=tuple(fields.get("teams", ())),
        team=fields.get("team", ""),
        owners=tuple(fields.get("owners", ())),
        issues=issues is not False,
        issue_label=issues.get("label") if isinstance(issues, Mapping) else None,
        connections=dict(fields.get("connections", {})),
    )


def resolve(files: Sequence[ProjectFile], notices: Sequence[str] = ()) -> ProjectSet:
    """Every subscription the files declare. A name or a repository given twice keeps the first."""
    problems: list[str] = [*notices, *(error for file in files for error in file.errors)]
    found: dict[str, Subscription] = {}
    by_repo: dict[str, Subscription] = {}
    for file in files:
        for name, fields in file.projects.items():
            subscription: Subscription = _subscription(name, fields, file.path)
            if name in found:
                problems.append(f'{file.path}: project "{name}" is also declared in {found[name].file}')
                continue
            repo: str = subscription.repo.lower()  # GitHub names ignore case
            if repo in by_repo:
                first: Subscription = by_repo[repo]
                problems.append(
                    f'{file.path}: project "{name}" follows {subscription.repo}, '
                    f'which project "{first.name}" in {first.file} already follows'
                )
                continue
            found[name] = by_repo[repo] = subscription
    return ProjectSet(subscriptions=found, files=tuple(files), problems=tuple(problems))


def _removed_folder_notices(home: Path) -> list[str]:
    """Says so when the home still has folders in ``bundles/``, so their projects do not vanish silently."""
    folder: Path = home / REMOVED_FOLDER
    if not folder.is_dir():
        return []
    left: bool = any(p.is_dir() and not p.name.startswith(("_", ".")) for p in folder.iterdir())
    return [REMOVED_NOTICE] if left else []


class ProjectLoader:
    """Reads a ``projects/`` folder with one reader per suffix, then resolves each project."""

    def __init__(self, readers: Mapping[str, ProjectReader]) -> None:
        self._readers = readers

    def load(self, folder: Path, home: Path) -> ProjectSet:
        read: list[ProjectFile] = []
        for path in pipe_files(folder, tuple(self._readers)):
            label: str = path.relative_to(home).as_posix() if path.is_relative_to(home) else str(path)
            read.append(self._readers[path.suffix].read(path, label))
        return resolve(read, _removed_folder_notices(home))


def build_project_loader(home: Path, *, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> ProjectLoader:
    """The usual loader for a home repository: YAML, and Python with the home and ``projects/`` importable."""
    yaml_reader = YamlProjectReader()
    python_reader = PythonProjectReader((home, home / FOLDER), timeout=timeout)
    return ProjectLoader({".yaml": yaml_reader, ".yml": yaml_reader, ".py": python_reader})


def load_projects(home: Path, *, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> ProjectSet:
    """Every subscription of the home repository at ``home``."""
    root: Path = Path(home).resolve()
    return build_project_loader(root, timeout=timeout).load(root / FOLDER, root)
