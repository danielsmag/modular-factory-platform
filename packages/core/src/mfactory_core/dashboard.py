"""What the dashboard reads, and where it comes from.

The shapes are the dashboard's ``/projects.json``, ``/queue.json`` and ``/planner.json``. Only the fields the
page needs to open are modelled; the rest arrive with the data. Callers ask a ``DashboardSource`` and never read
a project's files themselves: it also gives the pipe a new job runs (``pipeline``). ``EmptyDashboardSource``
answers with no projects.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from mfactory_core.errors import FactoryError
from mfactory_core.pipes.model import Pipeline


class ProjectError(FactoryError):
    """A project's files cannot be read, such as a repository GitHub does not serve."""


class ProjectNotFoundError(ProjectError):
    """No project has the name asked for."""


@dataclass(frozen=True, slots=True)
class Projects:
    projects: list[dict[str, Any]] = field(default_factory=list)
    plan_usage: dict[str, Any] | None = None
    problems: list[str] = field(default_factory=list)
    """Problems with the workspace itself, such as a broken subscription file or no GitHub token."""


@dataclass(frozen=True, slots=True)
class Queue:
    rows: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PlannerCounts:
    open: int = 0


@dataclass(frozen=True, slots=True)
class Planner:
    findings: list[dict[str, Any]] = field(default_factory=list)
    counts: PlannerCounts = field(default_factory=PlannerCounts)
    alert_at: str = "high"
    scanned_at: str | None = None
    next_due: str | None = None
    errors: list[str] = field(default_factory=list)


class DashboardSource(Protocol):
    def projects(self) -> Projects: ...

    def queue(self) -> Queue: ...

    def planner(self) -> Planner: ...

    def file(self, project: str, path: str) -> bytes | None:
        """One of the files a project row lists in ``files``, or None when the row lists no such file."""
        ...

    def project_teams(self) -> Mapping[str, str] | None:
        """Each project's team, "" for none. None: this source's projects have no teams, so all are open."""
        ...

    def repo(self, project: str) -> str:
        """The GitHub repository of ``project``, as ``owner/name``.

        Raises ProjectNotFoundError, or ProjectError when the project is not a GitHub repository.
        """
        ...

    def pipeline(self, project: str, name: str | None = None) -> Pipeline:
        """The project's pipe ``name``, or its default pipe, read now: what a new job runs.

        Raises ProjectNotFoundError, ProjectError, or PipeNotFoundError (which lists the pipe problems found).
        """
        ...


class EmptyDashboardSource:
    """A workspace with no projects, no queue and no findings."""

    def projects(self) -> Projects:
        return Projects()

    def queue(self) -> Queue:
        return Queue()

    def planner(self) -> Planner:
        return Planner()

    def file(self, project: str, path: str) -> bytes | None:
        return None

    def project_teams(self) -> None:
        return None

    def repo(self, project: str) -> str:
        raise ProjectNotFoundError(f'no project is named "{project}": the workspace has no projects')

    def pipeline(self, project: str, name: str | None = None) -> Pipeline:
        raise ProjectNotFoundError(f'no project is named "{project}": the workspace has no projects')
