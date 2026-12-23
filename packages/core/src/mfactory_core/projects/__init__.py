"""Project subscriptions: the GitHub repositories the platform follows, in the home repository's ``projects/``.

Subscription files declare projects in Python with ``mfactory.sdk.Project``, also exported here so
files written before the SDK still load. Core calls ``load_projects`` to read every subscription of
a home repository.
"""

from mfactory.sdk.projects import Project, ProjectDefinitionError
from mfactory_core.projects.loader import FOLDER, ProjectLoader, build_project_loader, load_projects
from mfactory_core.projects.model import (
    JiraFollow,
    ProjectError,
    ProjectFile,
    ProjectNotFoundError,
    ProjectSet,
    Subscription,
)

__all__ = [
    "FOLDER",
    "JiraFollow",
    "Project",
    "ProjectDefinitionError",
    "ProjectError",
    "ProjectFile",
    "ProjectLoader",
    "ProjectNotFoundError",
    "ProjectSet",
    "Subscription",
    "build_project_loader",
    "load_projects",
]
