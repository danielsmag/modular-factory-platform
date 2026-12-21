"""From declared pipes to Pipelines: ``extends`` merged step by step, and every problem found.

The built-in ``default`` pipe is used when the project declares none of that name. A pipe that
``extends`` another starts from it and overrides it step by step, key by key. A pipe with a problem
is reported and left out, so it cannot run; the other pipes are still there.

A project in a bundle also sees the bundle's pipes. The order is the project's, then the bundle's, then the
built-in, so the project's pipe of a name wins. ``extends: bundle:<name>`` starts from the bundle's pipe of that
name, and is how a project's pipe builds on a bundle pipe of its own name.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from mfactory_core.pipes.graph import graph_problems
from mfactory_core.pipes.model import (
    BUILTIN_FILE_LABEL,
    Declaration,
    Edge,
    PipeError,
    PipeFile,
    Pipeline,
    PipeSet,
    Step,
)
from mfactory_core.pipes.schema import step_errors

DEFAULT = "default"
BUILTIN_REF = "factory:default"
BUNDLE_PREFIX = "bundle:"
_STEP_FIELDS: frozenset[str] = frozenset({"type", "on", "enabled", "skip"})


def normalise_edges(steps: Mapping[str, Any]) -> dict[str, Any]:
    """Write every edge as a mapping, so `FAIL: build` and `FAIL: { max: 3 }` merge."""
    out: dict[str, Any] = {}
    for name, step in steps.items():
        if isinstance(step, dict) and isinstance(step.get("on"), dict):
            step = dict(step, on={k: {"to": v} if isinstance(v, str) else v for k, v in step["on"].items()})
        out[name] = step
    return out


def merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    """Mappings merge key by key; any other value replaces what was there."""
    out: dict[str, Any] = dict(base)
    for key, value in override.items():
        both: bool = isinstance(value, dict) and isinstance(out.get(key), dict)
        out[key] = merge(out[key], value) if both else value
    return out


@dataclass(slots=True)
class _Merged:
    name: str
    file: str
    extends: str | None
    description: str
    start: str
    escalate_to: str
    steps: dict[str, Any] = field(default_factory=dict)


def _merge_one(name: str, declaration: Declaration, file: str, base: _Merged | None) -> _Merged:
    parent: object = declaration.get("extends")
    return _Merged(
        name=name,
        file=file,
        extends=parent if isinstance(parent, str) else None,
        description=str(declaration.get("description") or (base.description if base else "")),
        start=str(declaration.get("start") or (base.start if base else "")),
        escalate_to=str(declaration.get("escalate_to") or (base.escalate_to if base else "")),
        steps=merge(base.steps if base else {}, normalise_edges(declaration.get("steps") or {})),
    )


class _Resolver:
    """Resolves ``extends`` for one set of files. Lives for one ``resolve()`` call."""

    def __init__(
        self,
        builtin: _Merged,
        declared: Mapping[str, tuple[Declaration, str]],
        outer: "_Resolver | None" = None,
    ) -> None:
        self._builtin = builtin
        self._declared = declared
        self._outer = outer
        """The bundle's pipes, looked in when this layer declares no pipe of a name."""
        self._done: dict[str, _Merged | None] = {}
        self.problems: list[str] = []

    def names(self) -> set[str]:
        """Every pipe name this layer can give, the built-in ``default`` included."""
        return {*self._declared, DEFAULT, *(self._outer.names() if self._outer else ())}

    def get(self, name: str, chain: tuple[str, ...] = ()) -> _Merged | None:
        if name in self._done:
            return self._done[name]
        if name in chain:
            self.problems.append(f"pipes extend each other in a loop: {' -> '.join((*chain, name))}")
            return None
        if name not in self._declared:
            if self._outer is not None:
                return self._outer.get(name)
            return self._builtin if name == DEFAULT else None
        declaration, file = self._declared[name]
        parent: object = declaration.get("extends")
        base: _Merged | None = None
        if parent == BUILTIN_REF:
            base = self._builtin
        elif isinstance(parent, str) and parent.startswith(BUNDLE_PREFIX):
            base = self._outer.get(parent[len(BUNDLE_PREFIX) :]) if self._outer else None
            if base is None:
                known = ", ".join(sorted(self._outer.names())) if self._outer else "none: the project is in no bundle"
                self.problems.append(
                    f'{file}: pipe "{name}" extends "{parent}", which is not a pipe of its bundle. '
                    f"Bundle pipes: {known}"
                )
                self._done[name] = None
                return None
        elif isinstance(parent, str):
            base = self.get(parent, (*chain, name))
            if base is None:
                if parent not in self.names():
                    known: str = ", ".join(sorted(self.names() - {name}))
                    self.problems.append(
                        f'{file}: pipe "{name}" extends "{parent}", which is not a pipe. Pipes: {known}'
                    )
                self._done[name] = None
                return None
        merged: _Merged = _merge_one(name, declaration, file, base)
        self._done[name] = merged
        return merged


def _build(merged: _Merged) -> tuple[Pipeline | None, list[str]]:
    """The Pipeline, or None and why it cannot run."""
    where: str = "the built-in pipe" if merged.file == BUILTIN_FILE_LABEL else merged.file
    problems: list[str] = []
    if not merged.steps:
        problems.append(f'{where}: pipe "{merged.name}" has no steps')
    for key in ("start", "escalate_to"):
        if not getattr(merged, key):
            problems.append(f'{where}: pipe "{merged.name}" needs {key}, or extends a pipe that has it')
    steps: dict[str, Step] = {}
    for name, fields in merged.steps.items():
        label: str = f'{where}: pipe "{merged.name}" step "{name}"'
        if not isinstance(fields, dict) or "type" not in fields:
            problems.append(f"{label} has no type, and the pipe it extends has no step of that name")
            continue
        found: list[str] = step_errors(fields, label)
        if found:
            problems += found
            continue
        edges: dict[str, Edge] = {}
        for outcome, edge in (fields.get("on") or {}).items():
            if "to" not in edge:
                problems.append(f"{label}: the {outcome} edge has a max but no `to`")
                continue
            edges[outcome] = Edge(to=edge["to"], max=edge.get("max"))
        steps[name] = Step(
            name=name,
            type=fields["type"],
            on=edges,
            enabled=fields.get("enabled", True),
            skip=fields.get("skip"),
            options={key: value for key, value in fields.items() if key not in _STEP_FIELDS},
        )
    if problems:
        return None, problems
    pipeline = Pipeline(
        name=merged.name,
        description=merged.description,
        file=merged.file,
        start=merged.start,
        escalate_to=merged.escalate_to,
        steps=steps,
        extends=merged.extends,
    )
    found = graph_problems(pipeline, where)
    return (None, found) if found else (pipeline, [])


def pipeline_from_declaration(name: str, declaration: Declaration, file: str = "") -> Pipeline:
    """A pipe from ``Pipeline.to_declaration()``, as a job keeps it. Raises PipeError if it no longer builds."""
    pipeline, problems = _build(_merge_one(name, declaration, file, None))
    if pipeline is None:
        raise PipeError(f'pipe "{name}" cannot be rebuilt: ' + "; ".join(problems))
    return pipeline


def _declared(files: Sequence[PipeFile]) -> tuple[dict[str, tuple[Declaration, str]], list[str]]:
    """Each pipe the files declare with its file, and the files' own problems. A name given twice keeps the first."""
    problems: list[str] = [error for file in files for error in file.errors]
    declared: dict[str, tuple[Declaration, str]] = {}
    for file in files:
        for name, declaration in file.pipes.items():
            if name in declared:
                problems.append(f'{file.path}: pipe "{name}" is also declared in {declared[name][1]}')
                continue
            declared[name] = (declaration, file.path)
    return declared, problems


def resolve(builtin: PipeFile, files: Sequence[PipeFile], inherited: Sequence[PipeFile] = ()) -> PipeSet:
    """Every pipe the files declare, with ``extends`` merged, plus the built-in ``default`` unless one is declared.

    ``inherited`` are the files of the project's bundle. Their pipes are there too, unless ``files`` declares one of
    the same name. Their problems are not reported here: they belong to the bundle, which reports them once.
    """
    if builtin.errors or DEFAULT not in builtin.pipes:
        raise PipeError("the built-in pipe is broken: " + ("; ".join(builtin.errors) or f"it has no `{DEFAULT}`"))
    base: _Merged = _merge_one(DEFAULT, builtin.pipes[DEFAULT], BUILTIN_FILE_LABEL, None)
    bundled, _ = _declared(inherited)
    outer: _Resolver | None = _Resolver(base, bundled) if inherited else None
    declared, problems = _declared(files)

    resolver = _Resolver(base, declared, outer)
    pipelines: dict[str, Pipeline] = {}
    for name in dict.fromkeys([DEFAULT, *bundled, *declared]):
        merged: _Merged | None = resolver.get(name)
        if merged is None:
            continue
        pipeline, found = _build(merged)
        if name in declared or name not in bundled:
            problems += found
        if pipeline is not None:
            pipelines[name] = pipeline
    return PipeSet(pipelines=pipelines, files=tuple(files), problems=tuple(problems + resolver.problems))
