"""Finding a home repository's subscription files, as pipes are found in ``factory/pipes/``.

Every ``*.yaml``, ``*.yml`` and ``*.py`` directly in ``projects/`` is a subscription file. A name that
starts with ``_`` or ``.`` is skipped, so helpers can sit next to them. A broken file is reported and
the others still load. A project name, or a repository, declared twice is an error naming both files.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final, Protocol

from mfactory_core.bundles import load_bundles
from mfactory_core.bundles.model import BundleSet
from mfactory_core.pipes.loader import pipe_files
from mfactory_core.pipes.yaml_format import YamlParseError, parse
from mfactory_core.projects.model import JiraFollow, ProjectFile, ProjectSet, Subscription
from mfactory_core.projects.schema import check
from mfactory_core.python_files import DEFAULT_TIMEOUT_SECONDS, CachedRunner, FileRunner, RunResult, SubprocessRunner

FOLDER: Final = "projects"  # in the home repository
SUFFIXES: Final[tuple[str, ...]] = (".yaml", ".yml", ".py")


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


def _jira(fields: Mapping[str, Any] | None) -> JiraFollow | None:
    if fields is None:
        return None
    return JiraFollow(
        project=fields["project"],
        label=fields.get("label"),
        open_sprint=fields.get("sprint") == "open",
        statuses=tuple(fields.get("from", ())),
        move=dict(fields.get("move", {})),
    )


def _subscription(name: str, fields: Mapping[str, Any], file: str, bundle: str | None) -> Subscription:
    issues: Any = fields.get("issues", {})  # False, or {"label": ...}, checked by the schema
    return Subscription(
        name=name,
        repo=fields["repo"],
        file=file,
        description=fields.get("description", ""),
        branch=fields.get("branch"),
        tags=tuple(fields.get("tags", ())),
        teams=tuple(fields.get("teams", ())),
        owners=tuple(fields.get("owners", ())),
        issues=issues is not False,
        issue_label=issues.get("label") if isinstance(issues, Mapping) else None,
        jira=_jira(fields.get("jira")),
        bundle=bundle,
    )


def resolve(files: Sequence[ProjectFile], bundles: BundleSet | None = None) -> ProjectSet:
    """Every subscription the files declare. A name, a repository, or a Jira project and label given twice keeps
    the first."""
    found_bundles: BundleSet = bundles or BundleSet()
    problems: list[str] = [*found_bundles.problems, *(error for file in files for error in file.errors)]
    found: dict[str, Subscription] = {}
    by_repo: dict[str, Subscription] = {}
    by_jira: dict[tuple[str, str | None], Subscription] = {}
    for file in files:
        for name, fields in file.projects.items():
            subscription: Subscription = _subscription(name, fields, file.path, file.bundle)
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
            if subscription.jira is not None:
                tickets: tuple[str, str | None] = (subscription.jira.project, subscription.jira.label)
                if tickets in by_jira:
                    other: Subscription = by_jira[tickets]
                    problems.append(
                        f'{file.path}: project "{name}" follows the same tickets of Jira project {tickets[0]} as '
                        f'project "{other.name}" in {other.file}. Give one of them another label'
                    )
                    continue
                by_jira[tickets] = subscription
            found[name] = by_repo[repo] = subscription
    return ProjectSet(subscriptions=found, files=tuple(files), problems=tuple(problems), bundles=found_bundles)


class ProjectLoader:
    """Reads a ``projects/`` folder with one reader per suffix, and the home's bundles, then resolves each project.

    Files in ``projects/`` come first, so a name or a repository they declare is the one a bundle is told it repeats.
    """

    def __init__(self, readers: Mapping[str, ProjectReader]) -> None:
        self._readers = readers

    def load(self, folder: Path, home: Path) -> ProjectSet:
        read: list[ProjectFile] = []
        for path in pipe_files(folder, tuple(self._readers)):
            label: str = path.relative_to(home).as_posix() if path.is_relative_to(home) else str(path)
            read.append(self._readers[path.suffix].read(path, label))
        bundles: BundleSet = load_bundles(home)
        read.extend(ProjectFile(b.file, "yaml", projects=b.projects, bundle=b.name) for b in bundles.bundles.values())
        return resolve(read, bundles)


def build_project_loader(home: Path, *, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> ProjectLoader:
    """The usual loader for a home repository: YAML, and Python with the home and ``projects/`` importable."""
    yaml_reader = YamlProjectReader()
    python_reader = PythonProjectReader((home, home / FOLDER), timeout=timeout)
    return ProjectLoader({".yaml": yaml_reader, ".yml": yaml_reader, ".py": python_reader})


def load_projects(home: Path, *, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> ProjectSet:
    """Every subscription of the home repository at ``home``."""
    root: Path = Path(home).resolve()
    return build_project_loader(root, timeout=timeout).load(root / FOLDER, root)
