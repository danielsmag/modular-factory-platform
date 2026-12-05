"""The mfactory SDK: what user files import, as Airflow 3 DAG files import ``airflow.sdk``.

Pipe files (a project's ``factory/pipes/``) and subscription files (a home's ``projects/``) import
from here and nothing else::

    from mfactory.sdk import Pipe, Project, agent, human, override

The SDK only builds declarations. The platform (``mfactory-core``) checks them against its schemas
and runs them, so the SDK needs nothing but the standard library.
"""

from mfactory.sdk.errors import DefinitionError
from mfactory.sdk.pipes import Pipe, PipeDefinitionError, StepRef, agent, human, override, step
from mfactory.sdk.projects import Project, ProjectDefinitionError

__all__ = [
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
