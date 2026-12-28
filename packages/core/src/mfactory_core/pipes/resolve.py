"""From declared pipes to Pipelines: ``extends`` merged step by step, and every problem found.

The built-in ``default`` pipe is used when the project declares none of that name. A pipe that
``extends`` another starts from it and overrides it step by step, key by key. A pipe with a problem
is reported and left out, so it cannot run; the other pipes are still there.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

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
    entry_name,
)
from mfactory_core.pipes.schema import step_errors

DEFAULT = "default"
BUILTIN_REF = "factory:default"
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

    def __init__(self, builtin: _Merged, declared: Mapping[str, tuple[Declaration, str]]) -> None:
        self._builtin = builtin
        self._declared = declared
        self._done: dict[str, _Merged | None] = {}
        self.problems: list[str] = []

    def names(self) -> set[str]:
        """Every pipe name there is, the built-in ``default`` included."""
        return {*self._declared, DEFAULT}

    def get(self, name: str, chain: tuple[str, ...] = ()) -> _Merged | None:
        if name in self._done:
            return self._done[name]
        if name in chain:
            self.problems.append(f"pipes extend each other in a loop: {' -> '.join((*chain, name))}")
            return None
        if name not in self._declared:
            return self._builtin if name == DEFAULT else None
        declaration, file = self._declared[name]
        parent: object = declaration.get("extends")
        base: _Merged | None = None
        if parent == BUILTIN_REF:
            base = self._builtin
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
    found = graph_problems(pipeline, where) + _pick_problems(pipeline, where)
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


def _pick_problems(pipeline: Pipeline, where: str) -> list[str]:
    """What is wrong with ``choose`` on its ``jobs`` steps, and with what the entries say for it."""
    problems: list[str] = []
    choosers: dict[str, str] = {}
    for step in pipeline.steps.values():
        if step.type != "jobs":
            continue
        label: str = f'{where}: pipe "{pipeline.name}" step "{step.name}"'
        entries: list[dict[str, Any]] = step.options["open"]
        chooser: str | None = step.options.get("choose")
        if chooser is None:
            if any("when" in entry or "always" in entry for entry in entries):
                problems.append(f"{label} has `when` or `always` in `open`, which need `choose`: the step that picks")
            continue
        if chooser not in pipeline.steps or pipeline.steps[chooser].type != "agent":
            problems.append(f'{label}: choose = "{chooser}" is not an agent step of this pipe')
        elif chooser in choosers:
            problems.append(f'{label}: "{chooser}" already picks for step "{choosers[chooser]}"')
        choosers[chooser] = step.name
        for entry in entries:
            if ("when" in entry) == ("always" in entry):
                problems.append(f'{label}: "{entry["title"]}" needs `when` or `always: true`, and not both')
            elif "when" in entry and entry_name(entry) in ("", "none"):
                problems.append(f'{label}: "{entry["title"]}" needs a `name` to be picked by, other than "none"')
        names: list[str] = [name for entry in entries if (name := entry_name(entry))]
        if twice := sorted({name for name in names if names.count(name) > 1}):
            problems.append(f"{label} has two entries named {', '.join(twice)}: give each a `name` of its own")
        if not any("when" in entry for entry in entries):
            problems.append(f"{label} has nothing to choose: give an entry `when`, or remove `choose`")
    return problems


def _sub_job_problems(pipeline: Pipeline, pipelines: Mapping[str, Pipeline]) -> list[str]:
    """What is wrong with the pipes its ``jobs`` steps name. A sub job opens none, so its pipe has no such step."""
    problems: list[str] = []
    for step in pipeline.steps.values():
        if step.type != "jobs":
            continue
        label: str = f'{pipeline.file}: pipe "{pipeline.name}" step "{step.name}"'
        for name in dict.fromkeys(entry["pipe"] for entry in step.options["open"] if "pipe" in entry):
            other: Pipeline | None = pipelines.get(name)
            if other is None:
                problems.append(f'{label} opens a job on "{name}", which is no pipe that loads')
            elif any(s.type == "jobs" and s.enabled for s in other.steps.values()):
                problems.append(f'{label} opens a job on "{name}", which opens jobs itself: a sub job cannot')
    return problems


_WRITTEN_BESIDE: Final = frozenset({"request", "diff.md", "sub-jobs.md", "waiting.md"})
"""What a step may read that is not a step's own answer: the job's text, the branch's diff, what its sub jobs
answered, and what was written when its wait ended."""


def _before(pipeline: Pipeline, step: str) -> set[str]:
    """The steps a job can have been at when it gets to ``step``: by any edge, or by being escalated."""

    def leads_to(name: str) -> set[str]:
        return {edge.to for edge in pipeline.steps[name].on.values()} | {pipeline.escalate_to}

    found: set[str] = set()
    for first in pipeline.steps:
        seen: set[str] = set()
        todo: list[str] = [*leads_to(first)]
        while todo:
            name: str = todo.pop()
            if name in pipeline.steps and name not in seen:
                seen.add(name)
                todo += leads_to(name)
        if step in seen:
            found.add(first)
    return found


def _read_problems(pipeline: Pipeline, given: Collection[str]) -> list[str]:
    """Names under ``reads`` that no job could be given: a misspelled one would hide a file from the agent without a
    word. ``given`` are the files a ``jobs`` step of any pipe hands its sub jobs."""
    problems: list[str] = []
    for step in pipeline.steps.values():
        if "reads" not in step.options:
            continue
        files: list[str] = sorted(f"{name}.md" for name in _before(pipeline, step.name))
        for name in step.options["reads"]:
            if name not in _WRITTEN_BESIDE and name not in files and name not in given:
                problems.append(
                    f'{pipeline.file}: pipe "{pipeline.name}" step "{step.name}": reads "{name}", which no step '
                    f"writes before it. It can read: {', '.join(['request', *files])}"
                )
    return problems


def resolve(builtin: PipeFile, files: Sequence[PipeFile]) -> PipeSet:
    """Every pipe the files declare, with ``extends`` merged, plus the built-in ``default`` unless one is declared.
    """
    if builtin.errors or DEFAULT not in builtin.pipes:
        raise PipeError("the built-in pipe is broken: " + ("; ".join(builtin.errors) or f"it has no `{DEFAULT}`"))
    base: _Merged = _merge_one(DEFAULT, builtin.pipes[DEFAULT], BUILTIN_FILE_LABEL, None)
    declared, problems = _declared(files)

    resolver = _Resolver(base, declared)
    pipelines: dict[str, Pipeline] = {}
    for name in dict.fromkeys([DEFAULT, *declared]):
        merged: _Merged | None = resolver.get(name)
        if merged is None:
            continue
        pipeline, found = _build(merged)
        problems += found
        if pipeline is not None:
            pipelines[name] = pipeline
    given: set[str] = {
        entry["shows"]
        for pipeline in pipelines.values()
        for step in pipeline.steps.values()
        if step.type == "jobs"
        for entry in step.options["open"]
        if "shows" in entry
    }
    for name, pipeline in list(pipelines.items()):
        if found := _sub_job_problems(pipeline, pipelines) + _read_problems(pipeline, given):
            problems += found
            del pipelines[name]
    return PipeSet(pipelines=pipelines, files=tuple(files), problems=tuple(problems + resolver.problems))
