"""The dashboard for one project, read from its repository: its settings and its pipes.

The API uses it when ``MFACTORY_API_REPO`` names a repository. The project row has the shape of a
project in ``/projects.json``; its ``jobs`` stay empty, since jobs are read from ``/api/v1/jobs``. Each call
reads the files again, so an edit shows on the page's next poll.
"""

from collections.abc import Mapping
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from typing import Any

from mfactory_core.bundles import Bundle, BundlePipes
from mfactory_core.config import (
    DEFAULT_SOURCE,
    LoadedSettings,
    PipesSettings,
    SettingsError,
    load_settings,
    setting_specs,
)
from mfactory_core.dashboard import Planner, ProjectError, ProjectNotFoundError, Projects, Queue
from mfactory_core.factory_files import list_factory_files, read_factory_file
from mfactory_core.pipes import (
    PipeFile,
    Pipeline,
    PipeLoader,
    PipeNotFoundError,
    PipeSet,
    PipesReport,
    build_loader,
    pipes_report,
)


def empty_row(project_id: str, name: str) -> dict[str, Any]:
    """A project row with nothing read yet, in the shape the page expects."""
    return {
        "id": project_id,
        "name": name,
        "path": "",
        "description": "",
        "error": None,
        "notice": None,
        "jobs": [],
        "version": "",
        "generated_at": "",
        "tools": [],
        "labels": {},
        "tracker": {},
        "trackers": [],
        "concurrency": None,
        "config": None,
        "pipelines": None,
        "files": [],
    }


class ProjectRows:
    """Builds a project's dashboard row from a folder that holds its ``factory/``: settings and pipes.

    It keeps one pipe loader per pipes folder and time limit, so a Python pipe file runs again only
    when it changes. A project in a bundle also gets the bundle's pipes and its default pipe.
    """

    def __init__(self, bundle_pipes: BundlePipes | None = None) -> None:
        self._loaders: dict[tuple[Path, float], PipeLoader] = {}
        self.bundle_pipes: BundlePipes = bundle_pipes or BundlePipes()

    def row(
        self, root: Path, env: Mapping[str, str], *, project_id: str, name: str, bundle: Bundle | None = None
    ) -> dict[str, Any]:
        loaded: LoadedSettings | None = None
        error: str | None = None
        try:
            loaded = load_settings(root, env)
        except SettingsError as e:
            error = f"{e}. Showing the pipes with the default settings."
        settings: PipesSettings = loaded.settings.pipes if loaded else PipesSettings()
        default: str = _default_pipe(loaded, bundle)
        report: PipesReport = pipes_report(
            self._pipes(root, settings, bundle), settings.folder, default, bundle.name if bundle else None
        )
        row: dict[str, Any] = empty_row(project_id, name) | {
            "path": str(root),
            "error": error,
            "config": _config_rows(loaded) if loaded else None,
            "pipelines": asdict(report),
            "files": [asdict(f) for f in list_factory_files(root)],
        }
        default = next((pipe for pipe in report.pipelines if pipe.name == report.default), None)
        if default is not None:
            row["graph"] = default.graph
        return row

    def pipeline(
        self, root: Path, env: Mapping[str, str], name: str | None = None, bundle: Bundle | None = None
    ) -> Pipeline:
        """The pipe ``name``, or the default pipe the settings (else the bundle) name, as the row shows it."""
        loaded: LoadedSettings | None = None
        with suppress(SettingsError):  # as the row does: the pipes still load with the default settings
            loaded = load_settings(root, env)
        settings: PipesSettings = loaded.settings.pipes if loaded else PipesSettings()
        found: PipeSet = self._pipes(root, settings, bundle)
        wanted: str = name or _default_pipe(loaded, bundle)
        if wanted in found.pipelines:
            return found.pipelines[wanted]
        known: str = ", ".join(found.pipelines) or "none"
        problems: str = "".join(f"\n  {problem}" for problem in found.problems)
        message: str = f'no pipe named "{wanted}" can run. Pipes: {known}'
        raise PipeNotFoundError(message + (f". Problems:{problems}" if problems else ""))

    def _pipes(self, root: Path, settings: PipesSettings, bundle: Bundle | None = None) -> PipeSet:
        folder: Path = root / settings.folder
        key: tuple[Path, float] = (folder, settings.load_timeout_seconds)
        for gone in [k for k in self._loaders if not k[0].parent.exists()]:
            del self._loaders[gone]  # an older commit's copy, removed
        if key not in self._loaders:
            self._loaders[key] = build_loader(folder, timeout=settings.load_timeout_seconds)
        inherited: list[PipeFile] = self.bundle_pipes.files(bundle) if bundle else []
        return self._loaders[key].load(folder, root, inherited)


def _default_pipe(loaded: LoadedSettings | None, bundle: Bundle | None) -> str:
    """The pipe a job runs when none is named: the repository's ``[pipes] default`` if set, else the bundle's."""
    chosen: bool = loaded is not None and loaded.sources.get("pipes.default", DEFAULT_SOURCE) != DEFAULT_SOURCE
    if not chosen and bundle is not None and bundle.default_pipe:
        return bundle.default_pipe
    return loaded.settings.pipes.default if loaded else PipesSettings().default


class RepoDashboardSource:
    """A workspace of one project, the repository at ``repo``. No queue and no planner findings yet."""

    def __init__(self, repo: Path, env: Mapping[str, str], rows: ProjectRows | None = None) -> None:
        self._repo = repo
        self._env = env
        self._rows: ProjectRows = rows or ProjectRows()

    def projects(self) -> Projects:
        return Projects(
            projects=[self._rows.row(self._repo, self._env, project_id=self._repo.name, name=self._repo.name)]
        )

    def queue(self) -> Queue:
        return Queue()

    def planner(self) -> Planner:
        return Planner()

    def file(self, project: str, path: str) -> bytes | None:
        return read_factory_file(self._repo, path) if project == self._repo.name else None

    def project_teams(self) -> None:
        return None

    def repo(self, project: str) -> str:
        if project != self._repo.name:
            raise ProjectNotFoundError(f'no project is named "{project}". Projects: {self._repo.name}')
        raise ProjectError(f"{project} is a folder on the server, not a GitHub repository")

    def pipeline(self, project: str, name: str | None = None) -> Pipeline:
        if project != self._repo.name:
            raise ProjectNotFoundError(f'no project is named "{project}". Projects: {self._repo.name}')
        return self._rows.pipeline(self._repo, self._env, name)


def _config_rows(loaded: LoadedSettings) -> list[dict[str, Any]]:
    """Every setting, its value and where it comes from, as the Settings table shows them."""
    return [
        {"key": spec.name, "value": loaded.value(spec.name), "source": loaded.sources[spec.name]}
        for spec in setting_specs()
    ]
