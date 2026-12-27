"""Pipes written in Python, as Airflow DAGs are. A file only builds pipes; the engine runs them.

A pipe file in ``factory/pipes/`` declares pipes the way ``with DAG(...)`` does::

    from mfactory.sdk import Pipe, agent, human, override

    with Pipe("hotfix", extends="default", description="Small fixes, no spec"):
        override("spec", enabled=False, skip="DONE")

    for service in ("billing", "auth"):
        with Pipe(f"{service}-feature", escalate_to="escalated"):
            build = agent("build", context=f"Only touch services/{service}/.")
            review = human("review", who="maintainer")
            build.on("DONE", review)
            review.on("APPROVE", "done").on("CHANGES", build, max=3)

Each ``Pipe`` produces the same declaration a YAML file holds. It is checked against the same
schema, so a Python pipe can do nothing a YAML pipe cannot.
"""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar, Token
from types import TracebackType
from typing import Any, Literal, Self

from mfactory.sdk.errors import DefinitionError

type StepKind = Literal["agent", "checks", "review", "human", "merge", "verify", "jobs"]
type Target = StepRef | str


class PipeDefinitionError(DefinitionError):
    """A Python pipe file builds a pipe the wrong way."""


def _plain(value: object) -> object:
    """A value as JSON holds it: tuples become lists, so the schema sees what YAML would give."""
    if isinstance(value, tuple | list):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    return value


class StepRef:
    """A step of a pipe being built. ``.on()`` adds the edges out of it."""

    def __init__(self, name: str, fields: dict[str, Any]) -> None:
        self.name = name
        self._fields = fields

    def on(self, outcome: str, to: Target, *, max: int | None = None) -> Self:
        """Send outcome ``outcome`` to step or end state ``to``, at most ``max`` times in a row."""
        target: str = to.name if isinstance(to, StepRef) else to
        edges: dict[str, Any] = self._fields.setdefault("on", {})
        if outcome in edges:
            raise PipeDefinitionError(f'step "{self.name}" already has an edge for {outcome}')
        edges[outcome] = target if max is None else {"to": target, "max": max}
        return self

    def __repr__(self) -> str:
        return f"StepRef({self.name!r})"


class Pipe:
    """One pipe. Inside ``with Pipe(...)``, ``agent()``, ``human()``, ``step()`` and ``override()`` add to it."""

    def __init__(
        self,
        name: str,
        *,
        description: str | None = None,
        extends: str | None = None,
        start: str | None = None,
        escalate_to: str | None = None,
    ) -> None:
        self.name = name
        self.description = description
        self.extends = extends
        self.start = start
        self.escalate_to = escalate_to
        self._steps: dict[str, dict[str, Any]] = {}
        self._token: Token[Pipe | None] | None = None
        registry: _Registry | None = _REGISTRY.get()
        if registry is not None:
            registry.add(self)

    def __enter__(self) -> Self:
        self._token = _CURRENT.set(self)
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        if self._token is not None:
            _CURRENT.reset(self._token)
            self._token = None

    def agent(
        self,
        name: str,
        *,
        role: str | None = None,
        instructions: str | None = None,
        context: str | None = None,
        tools: Sequence[str] | None = None,
        skills: Sequence[str] | None = None,
        rules: Sequence[str] | None = None,
        **options: object,
    ) -> StepRef:
        """An agent step."""
        named: dict[str, object] = {
            "role": role,
            "instructions": instructions,
            "context": context,
            "tools": tools,
            "skills": skills,
            "rules": rules,
        }
        return self.step(name, "agent", **named, **options)

    def human(
        self,
        name: str,
        *,
        who: str | Sequence[str] | dict[str, Any] | None = None,
        shows: str | None = None,
        ask: str | None = None,
        **options: object,
    ) -> StepRef:
        """A step that waits for a person: ``who`` may answer it."""
        return self.step(name, "human", who=who, shows=shows, ask=ask, **options)

    def step(self, name: str, kind: StepKind, **options: object) -> StepRef:
        """A step of any type. Keys are the ones a YAML step of that type has."""
        return self._add(name, {"type": kind, **options})

    def override(self, name: str, **options: object) -> StepRef:
        """Change a step of the pipe this one extends, key by key, without restating its type."""
        if self.extends is None:
            raise PipeDefinitionError(f'pipe "{self.name}": override("{name}") needs `extends=`')
        return self._add(name, dict(options))

    def declaration(self) -> dict[str, Any]:
        """This pipe as a YAML file would declare it."""
        out: dict[str, Any] = {}
        for key in ("description", "extends", "start", "escalate_to"):
            value: str | None = getattr(self, key)
            if value is not None:
                out[key] = value
        if "start" not in out and self.extends is None and self._steps:
            out["start"] = next(iter(self._steps))  # the first step, unless the pipe says otherwise
        out["steps"] = {name: dict(fields) for name, fields in self._steps.items()}
        return out

    def _add(self, name: str, fields: dict[str, object]) -> StepRef:
        if name in self._steps:
            raise PipeDefinitionError(f'pipe "{self.name}" already has a step "{name}"')
        kept: dict[str, Any] = {key: _plain(value) for key, value in fields.items() if value is not None}
        self._steps[name] = kept
        return StepRef(name, kept)

    def __repr__(self) -> str:
        return f"Pipe({self.name!r})"


def _current(call: str) -> Pipe:
    pipe: Pipe | None = _CURRENT.get()
    if pipe is None:
        raise PipeDefinitionError(f"{call}() must be called inside `with Pipe(...)`")
    return pipe


def agent(name: str, **options: Any) -> StepRef:
    """An agent step of the pipe in the enclosing ``with Pipe(...)``. Keywords as ``Pipe.agent``."""
    return _current("agent").agent(name, **options)


def human(name: str, **options: Any) -> StepRef:
    """A human step of the pipe in the enclosing ``with Pipe(...)``. Keywords as ``Pipe.human``."""
    return _current("human").human(name, **options)


def step(name: str, kind: StepKind, **options: object) -> StepRef:
    """A step of any type in the enclosing ``with Pipe(...)``."""
    return _current("step").step(name, kind, **options)


def override(name: str, **options: object) -> StepRef:
    """Change a step of the extended pipe, in the enclosing ``with Pipe(...)``."""
    return _current("override").override(name, **options)


class _Registry:
    """The pipes one file creates, in order."""

    def __init__(self) -> None:
        self._pipes: dict[str, Pipe] = {}

    def add(self, pipe: Pipe) -> None:
        if pipe.name in self._pipes:
            raise PipeDefinitionError(f'pipe "{pipe.name}" is created twice in this file')
        self._pipes[pipe.name] = pipe

    def document(self) -> dict[str, Any]:
        """The file as YAML would hold it: ``{"pipes": {...}}``."""
        return {"pipes": {name: pipe.declaration() for name, pipe in self._pipes.items()}}


_CURRENT: ContextVar[Pipe | None] = ContextVar("mfactory_current_pipe", default=None)
_REGISTRY: ContextVar[_Registry | None] = ContextVar("mfactory_pipe_registry", default=None)


@contextmanager
def collecting() -> Iterator[_Registry]:
    """Collect every ``Pipe`` created inside the block. ``mfactory.sdk.runner`` wraps a pipe file in it."""
    registry = _Registry()
    token: Token[_Registry | None] = _REGISTRY.set(registry)
    try:
        yield registry
    finally:
        _REGISTRY.reset(token)
