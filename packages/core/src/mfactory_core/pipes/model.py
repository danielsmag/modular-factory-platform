"""A pipe as core holds it, whichever format it was written in.

A pipe file, YAML or Python, produces a ``PipeFile``: the pipes it declares, as written. The resolver
merges ``extends`` and turns each declaration into a ``Pipeline``. A ``PipeSet`` is every pipe of a
project, the files read and the problems found.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from mfactory_core.errors import FactoryError

type Declaration = Mapping[str, Any]
"""One pipe as a file declares it: ``description``, ``extends``, ``start``, ``escalate_to``, ``steps``."""

type FileFormat = Literal["yaml", "python"]

BUILTIN_FILE_LABEL = "built-in"
"""The ``file`` of a pipe that ships with core."""


class PipeError(FactoryError):
    """A pipe cannot be loaded or used."""


class PipeNotFoundError(PipeError):
    """No pipe has the name asked for."""


@dataclass(frozen=True, slots=True)
class Edge:
    """Where an outcome leads, and how many times in a row it may (``max``)."""

    to: str
    max: int | None = None

    def to_declaration(self) -> str | dict[str, Any]:
        return self.to if self.max is None else {"to": self.to, "max": self.max}


@dataclass(frozen=True, slots=True)
class Step:
    name: str
    type: str
    on: Mapping[str, Edge] = field(default_factory=dict)
    enabled: bool = True
    skip: str | None = None
    options: Mapping[str, Any] = field(default_factory=dict)
    """Every other key the step has, by type: ``who``, ``tools``, ``context``, ``commands`` …"""

    def to_declaration(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": self.type}
        if not self.enabled:
            out["enabled"] = False
        if self.skip is not None:
            out["skip"] = self.skip
        out.update(self.options)
        if self.on:
            out["on"] = {outcome: edge.to_declaration() for outcome, edge in self.on.items()}
        return out


@dataclass(frozen=True, slots=True)
class Pipeline:
    name: str
    description: str
    file: str
    """Where it is declared: a path relative to the repository, or ``built-in``."""
    start: str
    escalate_to: str
    steps: Mapping[str, Step]
    extends: str | None = None

    def to_declaration(self) -> dict[str, Any]:
        """The pipe with ``extends`` merged in, in the form a YAML file would hold it."""
        out: dict[str, Any] = {}
        if self.description:
            out["description"] = self.description
        out["start"] = self.start
        out["escalate_to"] = self.escalate_to
        out["steps"] = {name: step.to_declaration() for name, step in self.steps.items()}
        return out

    @property
    def digest(self) -> str:
        """A hash of what the pipe does, not of its name or file. The same pipe in YAML and Python has one digest.

        A job records it when it starts, so editing the pipe does not change a job already running.
        """
        text: str = json.dumps(self.to_declaration(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(text.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class PipeFile:
    """One file's pipes as written, before ``extends`` is merged. A broken file declares none."""

    path: str
    format: FileFormat
    pipes: Mapping[str, Declaration] = field(default_factory=dict)
    errors: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PipeSet:
    pipelines: Mapping[str, Pipeline]
    files: tuple[PipeFile, ...] = ()
    problems: tuple[str, ...] = ()

    def get(self, name: str) -> Pipeline:
        try:
            return self.pipelines[name]
        except KeyError:
            known: str = ", ".join(self.pipelines) or "none"
            raise PipeNotFoundError(f'no pipe is named "{name}". Pipes: {known}') from None


def entry_name(entry: Mapping[str, Any]) -> str:
    """What the agent that picks calls an entry of a ``jobs`` step's ``open``, "" when it has no name."""
    return str(entry.get("name") or entry.get("team") or "")
