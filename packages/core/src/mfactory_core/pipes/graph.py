"""The checks that keep a pipe's graph runnable and finite, ported from modular-factory's ``graph.py``.

The schema checks each step on its own. These checks look at the pipe as a whole, once ``extends``
is merged: every edge leads somewhere, ``start`` and ``escalate_to`` name the right steps, every
enabled step can be reached, and no loop can turn forever.

Which outcomes a step must have (``READY`` and ``BLOCKED`` for build, ``PASS`` and ``FAIL`` for
checks) is left to the contracts of plan A1.
"""

from collections.abc import Mapping
from typing import Final

from mfactory_core.pipes.model import Edge, Pipeline, Step

END_STATES: Final[frozenset[str]] = frozenset({"done", "rejected", "failed"})


def live_edges(step: Step) -> Mapping[str, Edge]:
    """The edges a job can leave this step by: all of them, or only ``skip`` when it is off."""
    if step.enabled:
        return step.on
    if step.skip is not None and step.skip in step.on:
        return {step.skip: step.on[step.skip]}
    return {}


def graph_problems(pipeline: Pipeline, where: str) -> list[str]:
    """Every way the pipe's graph is broken, each naming the key to fix. ``where`` names the file."""
    label: str = f'{where}: pipe "{pipeline.name}"'
    problems: list[str] = _edge_problems(pipeline, label)
    if problems:
        return problems
    problems = _entry_problems(pipeline, label)
    if problems:
        return problems
    problems = _unreachable(pipeline, label)
    loop: list[str] | None = _unbounded_loop(pipeline.steps)
    if loop is not None:
        problems.append(
            f"{label}: the loop {' -> '.join(loop)} has no edge with max and no human step, "
            "so a job could go round it forever. Add max to one of its edges"
        )
    return problems


def _edge_problems(pipeline: Pipeline, label: str) -> list[str]:
    problems: list[str] = []
    targets: str = f"Steps: {', '.join(pipeline.steps)}; end states: {', '.join(sorted(END_STATES))}"
    for name, step in pipeline.steps.items():
        step_label: str = f'{label} step "{name}"'
        if not step.on:
            problems.append(f"{step_label} has no edges: say where each outcome goes under `on`")
            continue
        for outcome, edge in step.on.items():
            if edge.to not in pipeline.steps and edge.to not in END_STATES:
                problems.append(f'{step_label}: the {outcome} edge points at unknown step "{edge.to}". {targets}')
        if not step.enabled and step.skip not in step.on:
            problems.append(
                f"{step_label} is off, so `skip` must name the outcome it continues with: {', '.join(step.on)}"
            )
    return problems


def _entry_problems(pipeline: Pipeline, label: str) -> list[str]:
    problems: list[str] = []
    if pipeline.start not in pipeline.steps:
        problems.append(f'{label}: start = "{pipeline.start}" is not a step. Steps: {", ".join(pipeline.steps)}')
    escalate: Step | None = pipeline.steps.get(pipeline.escalate_to)
    if escalate is None or escalate.type != "human" or not escalate.enabled:
        problems.append(f'{label}: escalate_to = "{pipeline.escalate_to}" must be an enabled human step')
    return problems


def _unreachable(pipeline: Pipeline, label: str) -> list[str]:
    """Enabled steps no job can get to, following only the edges a job can really take."""
    todo: list[str] = [pipeline.start, pipeline.escalate_to]
    # A person who merges by hand follows a disabled merge step's MERGED edge without entering that step.
    for step in pipeline.steps.values():
        if step.type == "merge" and not step.enabled and "MERGED" in step.on:
            todo.append(step.on["MERGED"].to)
    seen: set[str] = set()
    while todo:
        name: str = todo.pop()
        if name in seen or name in END_STATES:
            continue
        seen.add(name)
        todo += [edge.to for edge in live_edges(pipeline.steps[name]).values()]
    return [
        f'{label} step "{name}" can\'t be reached from start = "{pipeline.start}". '
        "Point an edge at it, or set enabled: false"
        for name, step in pipeline.steps.items()
        if step.enabled and name not in seen
    ]


def _unbounded_loop(steps: Mapping[str, Step]) -> list[str] | None:
    """The first loop with no edge that has ``max`` and no enabled human step, as a path, or None.

    A disabled step's edges have no limit: the job passes through without the step counting.
    """

    def unbounded(name: str) -> list[str]:
        step: Step = steps[name]
        if step.enabled and step.type == "human":
            return []  # a person decides each time
        return [
            edge.to for edge in live_edges(step).values() if (not step.enabled or edge.max is None) and edge.to in steps
        ]

    state: dict[str, str] = {}

    def visit(name: str, path: list[str]) -> list[str] | None:
        state[name] = "open"
        for nxt in unbounded(name):
            if state.get(nxt) == "open":
                return [*path[path.index(nxt) :], nxt]
            if nxt not in state and (found := visit(nxt, [*path, nxt])) is not None:
                return found
        state[name] = "done"
        return None

    for name in steps:
        if name not in state and (loop := visit(name, [name])) is not None:
            return loop
    return None
