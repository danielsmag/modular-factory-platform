"""The mfactory SDK: what user files import, as Airflow 3 DAG files import ``airflow.sdk``.

Pipe files (a project's ``factory/pipes/``) and subscription files (a home's ``projects/``) import
from here and nothing else::

    from mfactory.sdk import Pipe, Project, agent, human, override

An agent's ``tools.py`` reads a connection made in the web with ``Connection.get("<id>")``.

The SDK only builds declarations. The platform (``mfactory-core``) checks them against its schemas
and runs them, so the SDK needs nothing but the standard library.
"""

from mfactory.sdk.connections import Connection
from mfactory.sdk.errors import ConnectionNotFoundError, DefinitionError
from mfactory.sdk.pipes import Pipe, PipeDefinitionError, StepRef, agent, human, override, step
from mfactory.sdk.projects import Project, ProjectDefinitionError

__all__ = [
    "Connection",
    "ConnectionNotFoundError",
    "DefinitionError",
    "Pipe",
    "PipeDefinitionError",
    "Project",
    "ProjectDefinitionError",
    "StepRef",
    "agent",
    "human",
    "override",
    "step",
]
