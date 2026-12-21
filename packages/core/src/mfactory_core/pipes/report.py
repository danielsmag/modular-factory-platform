"""A project's pipes as the dashboard reads them: each pipe's graph and YAML, each file, and every problem.

The shape is the ``pipelines`` field of a project in ``/projects.json``, as the
dashboard serves it. The page draws the Settings pipes panel from it, and shows a banner on every
other view while ``problems`` is not empty.
"""

from dataclasses import dataclass, field
from typing import Any

from mfactory_core.pipes.graph import END_STATES
from mfactory_core.pipes.model import Pipeline, PipeSet
from mfactory_core.pipes.yaml_format import dump_yaml


@dataclass(frozen=True, slots=True)
class PipeFileReport:
    path: str
    format: str
    names: list[str]
    """The pipes the file declares, loaded or not."""
    errors: list[str]
    """Why the file could not be read. Problems found later, in the pipes it declares, are in ``problems``."""


@dataclass(frozen=True, slots=True)
class PipeReport:
    name: str
    description: str
    file: str
    extends: str | None
    start: str
    escalate_to: str
    steps: int
    yaml: str
    graph: dict[str, Any]
    bundle: str | None = None
    """The bundle the pipe comes from. None: the repository's, or the built-in pipe."""


@dataclass(frozen=True, slots=True)
class PipesReport:
    folder: str
    default: str | None
    """The pipe a job runs when none is named, when it loaded."""
    pipelines: list[PipeReport] = field(default_factory=list)
    files: list[PipeFileReport] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    """Every problem: a file that cannot be read, or a pipe left out. A pipe with a problem does not run."""
    ask: bool = False
    legacy: bool = False
    """Always false: the platform reads no ``[steps.*]`` from ``factory.toml``."""


def graph_view(pipeline: Pipeline) -> dict[str, Any]:
    """The pipe as the dashboard draws it: steps in order, each with its edges."""
    return {
        "pipeline": pipeline.name,
        "start": pipeline.start,
        "escalate_to": pipeline.escalate_to,
        "end_states": sorted(END_STATES),
        "steps": [
            {
                "name": step.name,
                "type": step.type,
                "enabled": step.enabled,
                "skip": step.skip,
                "who": step.options.get("who"),
                "edges": [{"outcome": outcome, "to": edge.to, "max": edge.max} for outcome, edge in step.on.items()],
            }
            for step in pipeline.steps.values()
        ],
    }


def pipes_report(found: PipeSet, folder: str, default: str, bundle: str | None = None) -> PipesReport:
    """What the dashboard shows of ``found``. ``folder`` and ``default`` come from the ``[pipes]`` settings.

    ``bundle`` is the project's bundle: a pipe declared in its ``bundles/<bundle>/pipes/`` is marked as its.
    """
    prefix: str = f"bundles/{bundle}/pipes/"
    return PipesReport(
        folder=folder,
        default=default if default in found.pipelines else None,
        pipelines=[
            PipeReport(
                name=pipe.name,
                description=pipe.description,
                file=pipe.file,
                extends=pipe.extends,
                start=pipe.start,
                escalate_to=pipe.escalate_to,
                steps=len(pipe.steps),
                yaml=dump_yaml(pipe),
                graph=graph_view(pipe),
                bundle=bundle if bundle and pipe.file.startswith(prefix) else None,
            )
            for pipe in found.pipelines.values()
        ],
        files=[
            PipeFileReport(path=file.path, format=file.format, names=list(file.pipes), errors=list(file.errors))
            for file in found.files
        ],
        problems=list(found.problems),
    )
