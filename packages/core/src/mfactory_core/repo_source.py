"""The dashboard for one project, read from its repository: its settings and its pipes.

The API uses it when ``MFACTORY_API_REPO`` names a repository. The project row has the shape of a
project in modular-factory's ``/projects.json``, with no jobs: jobs come with the engine and job
state (plan D9). Each call reads the files again, so an edit shows on the page's next poll.
"""

from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

from mfactory_core.config import LoadedSettings, PipesSettings, SettingsError, load_settings, setting_specs
from mfactory_core.dashboard import Planner, Projects, Queue
from mfactory_core.pipes import PipeLoader, PipesReport, build_loader, pipes_report


class RepoDashboardSource:
    """A workspace of one project, the repository at ``repo``. No queue and no planner findings yet."""

    def __init__(self, repo: Path, env: Mapping[str, str]) -> None:
        self._repo = repo
        self._env = env
        # One loader per folder and time limit, so a Python pipe file runs again only when it changes.
        self._loaders: dict[tuple[str, float], PipeLoader] = {}

    def projects(self) -> Projects:
        return Projects(projects=[self._project()])

    def queue(self) -> Queue:
        return Queue()

    def planner(self) -> Planner:
        return Planner()

    def _project(self) -> dict[str, Any]:
        loaded: LoadedSettings | None = None
        error: str | None = None
        try:
            loaded = load_settings(self._repo, self._env)
        except SettingsError as e:
            error = f"{e}. Showing the pipes with the default settings."
        settings: PipesSettings = loaded.settings.pipes if loaded else PipesSettings()
        report: PipesReport = self._pipes(settings)
        default = next((pipe for pipe in report.pipelines if pipe.name == report.default), None)
        row: dict[str, Any] = {
            "id": self._repo.name,
            "name": self._repo.name,
            "path": str(self._repo),
            "description": "",
            "error": error,
            "notice": None,
            "jobs": [],
            "version": "",
            "generated_at": "",
            "tools": [],
            "labels": {},
            "tracker": {},
            "trackers": [],
            "concurrency": None,
            "config": _config_rows(loaded) if loaded else None,
            "pipelines": asdict(report),
        }
        if default is not None:
            row["graph"] = default.graph
        return row

    def _pipes(self, settings: PipesSettings) -> PipesReport:
        key: tuple[str, float] = (settings.folder, settings.load_timeout_seconds)
        folder: Path = self._repo / settings.folder
        if key not in self._loaders:
            self._loaders[key] = build_loader(folder, timeout=settings.load_timeout_seconds)
        return pipes_report(self._loaders[key].load(folder, self._repo), settings.folder, settings.default)


def _config_rows(loaded: LoadedSettings) -> list[dict[str, Any]]:
    """Every setting, its value and where it comes from, as the Settings table shows them."""
    return [
        {"key": spec.name, "value": loaded.value(spec.name), "source": loaded.sources[spec.name]}
        for spec in setting_specs()
    ]
