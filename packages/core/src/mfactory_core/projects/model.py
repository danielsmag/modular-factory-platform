"""A project subscription: a GitHub repository the platform follows, and who and what it is for.

A subscription file, YAML or Python, or a bundle's ``bundle.yaml``, produces a ``ProjectFile``: the projects it
declares, as written. The loader turns each declaration into a ``Subscription``. A ``ProjectSet`` is every
subscription of a home repository, the files read and the problems found.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from mfactory_core.bundles.model import BundleSet
from mfactory_core.errors import FactoryError

type FileFormat = str  # "yaml" or "python"


class ProjectError(FactoryError):
    """A subscription cannot be loaded or used."""


class ProjectNotFoundError(ProjectError):
    """No project has the name asked for."""


@dataclass(frozen=True, slots=True)
class JiraFollow:
    """Which Jira tickets become a project's jobs: open ones of ``project`` with the label."""

    project: str
    """The Jira project's key, such as ``ABC``."""
    label: str | None = None
    """The label a ticket needs. None: the platform's ``[issues] label``."""
    open_sprint: bool = False
    """True: only tickets in an open sprint, not the backlog."""
    statuses: tuple[str, ...] = ()
    """Only tickets in one of these statuses. Empty: in any that is not done."""
    move: Mapping[str, str] = field(default_factory=dict)
    """The status a ticket gets when its job enters a step, or ends: ``{"build": "In Development"}``. At a step that is
    not here the ticket stays where it is."""


@dataclass(frozen=True, slots=True)
class Subscription:
    name: str
    repo: str
    """The GitHub repository, as ``owner/name``."""
    file: str
    """Where it is declared, relative to the home repository."""
    description: str = ""
    branch: str | None = None
    """None: the repository's default branch."""
    tags: tuple[str, ...] = ()
    teams: tuple[str, ...] = ()
    """GitHub teams, as ``org/team-slug``."""
    owners: tuple[str, ...] = ()
    """GitHub usernames."""
    issues: bool = True
    """False: no issue of this repository becomes a job."""
    issue_label: str | None = None
    """The label an issue needs to become a job. None: the platform's ``[issues] label``."""
    jira: JiraFollow | None = None
    """The Jira tickets that become jobs too. None: no ticket does."""
    bundle: str | None = None
    """The bundle that declares it. None: a file in ``projects/``."""

    @property
    def org(self) -> str:
        """The repository's owner: an organization, or a user for a personal repository."""
        return self.repo.split("/", 1)[0]

    @property
    def url(self) -> str:
        return f"https://github.com/{self.repo}"


@dataclass(frozen=True, slots=True)
class ProjectFile:
    """One file's projects as written. A broken file declares none."""

    path: str
    format: FileFormat
    projects: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    errors: tuple[str, ...] = ()
    bundle: str | None = None
    """The bundle whose ``bundle.yaml`` this is. None: a file in ``projects/``."""


@dataclass(frozen=True, slots=True)
class ProjectSet:
    subscriptions: Mapping[str, Subscription]
    files: tuple[ProjectFile, ...] = ()
    problems: tuple[str, ...] = ()
    bundles: BundleSet = field(default_factory=BundleSet)
    """The bundles the home has. Their projects are in ``subscriptions``; their problems are in ``problems``."""

    def get(self, name: str) -> Subscription:
        try:
            return self.subscriptions[name]
        except KeyError:
            known: str = ", ".join(self.subscriptions) or "none"
            raise ProjectNotFoundError(f'no project is named "{name}". Projects: {known}') from None
