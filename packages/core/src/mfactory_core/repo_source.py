"""The dashboard for one project, read from its repository: its settings and its pipes.

The API uses it when ``MFACTORY_API_REPO`` names a repository. The project row has the shape of a
project in ``/projects.json``, with no jobs: jobs come with the engine and job
state (plan D9). Each call reads the files again, so an edit shows on the page's next poll.
"""

from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

from mfactory_core.config import LoadedSettings, PipesSettings, SettingsError, load_settings, setting_specs
from mfactory_core.dashboard import Planner, Projects, Queue
from mfactory_core.factory_files import list_factory_files, read_factory_file
from mfactory_core.pipes import PipeLoader, PipesReport, build_loader, pipes_report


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
    when it changes.
    """

    def __init__(self) -> None:
        self._loaders: dict[tuple[Path, float], PipeLoader] = {}

    def row(self, root: Path, env: Mapping[str, str], *, project_id: str, name: str) -> dict[str, Any]:
        loaded: LoadedSettings | None = None
        error: str | None = None
        try:
            loaded = load_settings(root, env)
        except SettingsError as e:
            error = f"{e}. Showing the pipes with the default settings."
        settings: PipesSettings = loaded.settings.pipes if loaded else PipesSettings()
        report: PipesReport = self._pipes(root, settings)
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

    def _pipes(self, root: Path, settings: PipesSettings) -> PipesReport:
        folder: Path = root / settings.folder
        key: tuple[Path, float] = (folder, settings.load_timeout_seconds)
        for gone in [k for k in self._loaders if not k[0].parent.exists()]:
            del self._loaders[gone]  # an older commit's copy, removed
        if key not in self._loaders:
            self._loaders[key] = build_loader(folder, timeout=settings.load_timeout_seconds)
        return pipes_report(self._loaders[key].load(folder, root), settings.folder, settings.default)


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


def _config_rows(loaded: LoadedSettings) -> list[dict[str, Any]]:
    """Every setting, its value and where it comes from, as the Settings table shows them."""
    return [
        {"key": spec.name, "value": loaded.value(spec.name), "source": loaded.sources[spec.name]}
        for spec in setting_specs()
    ]
