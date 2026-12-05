"""Project subscriptions: the GitHub repositories the platform follows, in the home repository's ``projects/``.

Subscription files import ``Project`` from here to declare projects in Python. Core calls
``load_projects`` to read every subscription of a home repository.
"""

from mfactory_core.projects.dsl import Project, ProjectDefinitionError
from mfactory_core.projects.loader import FOLDER, ProjectLoader, build_project_loader, load_projects
from mfactory_core.projects.model import ProjectError, ProjectFile, ProjectNotFoundError, ProjectSet, Subscription

__all__ = [
    "FOLDER",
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
