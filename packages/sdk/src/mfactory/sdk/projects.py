"""Project subscriptions written in Python, as Airflow DAGs are. A file only declares them.

A file in the home repository's ``projects/`` folder creates ``Project`` objects::

    from mfactory.sdk import Project

    Project("acme/payments-api", tags=["backend", "pci"], teams=["acme/payments"], owners=["dana"])
    Project("acme/docs", issues=False)                       # no issue of it becomes a job
    Project("acme/ops", issues={"label": "needs-factory"})   # another label than the platform's
    Project("acme/shop", jira={"project": "ABC"})            # labelled Jira tickets become jobs too

    for name in ("web", "admin"):
        Project(f"acme/{name}", tags=["frontend"], teams=["acme/web"], owners=["noa"])

Each ``Project`` produces the same declaration a YAML file holds and is checked against the same
schema, so a Python file can declare nothing a YAML file cannot. Loops and helpers keep many similar
repositories short. Outside the loader a ``Project`` is a plain object, so it can be used in tests.
"""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Any

from mfactory.sdk.errors import DefinitionError


class ProjectDefinitionError(DefinitionError):
    """A Python subscription file declares a project the wrong way."""


class Project:
    """One subscription. Creating it inside the loader registers it; ``name`` defaults to the repository's name."""

    def __init__(
        self,
        repo: str,
        *,
        name: str | None = None,
        description: str = "",
        branch: str | None = None,
        tags: Sequence[str] = (),
        teams: Sequence[str] = (),
        owners: Sequence[str] = (),
        issues: bool | Mapping[str, str] = True,
        jira: Mapping[str, Any] | None = None,
    ) -> None:
        """``issues``: False takes no issues from the repository; ``{"label": "..."}`` sets the label an issue needs.

        ``jira``: the Jira tickets that become jobs, as ``{"project": "ABC"}``, with ``label``, ``sprint`` (``"open"``)
        and ``from`` (a list of statuses) to narrow them, and ``move`` (a pipe's step to a status) to move them.
        """
        for key, value in (("tags", tags), ("teams", teams), ("owners", owners)):
            if isinstance(value, str):
                raise ProjectDefinitionError(f'{key} must be a list, as {key}=["{value}"]')
        self.repo = repo
        self.name: str = name if name is not None else repo.rsplit("/", 1)[-1].lower()
        self.description = description
        self.branch = branch
        self.tags: tuple[str, ...] = tuple(tags)
        self.teams: tuple[str, ...] = tuple(teams)
        self.owners: tuple[str, ...] = tuple(owners)
        self.issues: bool | Mapping[str, str] = issues
        self.jira: Mapping[str, Any] | None = jira
        registry: _Registry | None = _REGISTRY.get()
        if registry is not None:
            registry.add(self)

    def declaration(self) -> dict[str, Any]:
        """The project as a YAML file would hold it, without its name."""
        out: dict[str, Any] = {"repo": self.repo}
        if self.description:
            out["description"] = self.description
        if self.branch is not None:
            out["branch"] = self.branch
        for key in ("tags", "teams", "owners"):
            if getattr(self, key):
                out[key] = list(getattr(self, key))
        if self.issues is not True:
            out["issues"] = self.issues if self.issues is False else dict(self.issues)
        if self.jira is not None:
            out["jira"] = dict(self.jira)
        return out

    def __repr__(self) -> str:
        return f"Project({self.repo!r}, name={self.name!r})"


class _Registry:
    """The projects one file creates, in order."""

    def __init__(self) -> None:
        self._projects: dict[str, Project] = {}

    def add(self, project: Project) -> None:
        if project.name in self._projects:
            raise ProjectDefinitionError(
                f'project "{project.name}" is created twice in this file. Give one of them name="..."'
            )
        self._projects[project.name] = project

    def document(self) -> dict[str, Any]:
        """The file as YAML would hold it: ``{"projects": {...}}``."""
        return {"projects": {name: project.declaration() for name, project in self._projects.items()}}


_REGISTRY: ContextVar[_Registry | None] = ContextVar("mfactory_project_registry", default=None)


@contextmanager
def collecting() -> Iterator[_Registry]:
    """Collect every ``Project`` created inside the block. ``mfactory.sdk.runner`` wraps a file in it."""
    registry = _Registry()
    token: Token[_Registry | None] = _REGISTRY.set(registry)
    try:
        yield registry
    finally:
        _REGISTRY.reset(token)
