"""An agent as the platform holds it: its settings with ``extends`` merged in, and its eval cases.

A default agent ships inside this package. A draft is a folder in the home's ``agents/``. Either one
becomes an ``AgentSpec``; an ``AgentSet`` is every agent found and every problem with a folder that
could not be read.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal

from mfactory_core.errors import FactoryError

type AgentKind = Literal["default", "extends", "custom", "remote"]
"""``default`` ships with the app; ``extends`` is a home folder on top of a default; ``custom`` stands alone;
``remote`` runs elsewhere, and the platform only asks it (ADR 0030)."""

type WorkspaceMode = Literal["none", "read", "write"]
"""What an agent may do with the project's files: ``none`` answers from text, ``read`` looks around and runs commands in
a workspace, ``write`` also changes files there, and the worker commits the changes."""

type ConnectionTools = Literal["read"] | tuple[str, ...]
"""What an agent may use of a connection: every tool its server marks as read-only, or the tools named."""

BUILTIN_SOURCE: Final = "built-in"
"""The ``source`` of a default agent."""
DEFAULT_MAX_STEPS: Final = 25
DEFAULT_PASS_RATE: Final = 1.0


class AgentError(FactoryError):
    """An agent cannot be loaded, run or evaluated."""


class AgentNotFoundError(AgentError):
    """No agent has the name asked for."""


@dataclass(frozen=True, slots=True)
class Expectation:
    """What an answer must show. Each check given must pass."""

    outcome: str | None = None
    """The ``OUTCOME:`` word the answer ends with."""
    contains: tuple[str, ...] = ()
    """Words the answer contains, in any letter case."""
    tools: tuple[str, ...] = ()
    """Tools the agent called, in any order."""
    judge: str | None = None
    """A sentence an LLM judge checks the answer against."""


@dataclass(frozen=True, slots=True)
class EvalCase:
    name: str
    input: str
    expect: Expectation


@dataclass(frozen=True, slots=True)
class AgentSpec:
    """One agent, ready to run: ``extends`` is merged, and every file it names has been read."""

    name: str
    kind: AgentKind
    description: str
    model: str
    """``provider:model``, as LangChain names it. The key comes from a connection or the environment, never from the
    agent. Empty for a remote agent."""
    base_prompt: str
    """The prompt: a default's own, or the one the folder gives."""
    extra_prompt: str
    """What ``extra_prompt`` adds after ``base_prompt``. Empty unless the agent extends a default."""
    tools: tuple[str, ...]
    """Functions in the folder's ``tools.py``. Never imported by the API: see ``mfactory_agents.tools``."""
    outcomes: tuple[str, ...]
    max_steps: int
    cases: tuple[EvalCase, ...]
    """A default's cases first, then the folder's own; an own case replaces a default's of the same name."""
    pass_rate: float
    source: str
    """``built-in``, or the folder relative to the home: ``agents/reviewer``."""
    extends: str | None = None
    folder: Path | None = None
    """The draft's folder, where ``tools.py`` is run from. None for a default."""
    tools_source: str = ""
    """The text of ``tools.py``: part of what a deployment is, so editing a tool changes ``content_hash``."""
    workspace: WorkspaceMode = "none"
    key: str | None = None
    """The id of the connection the model's API key comes from. None: ``<provider>_default``, else the environment."""
    connections: Mapping[str, ConnectionTools] = field(default_factory=dict)
    """The systems the agent may use, by connection id. See ``mfactory_agents.mcp_tools``."""
    timeout_minutes: int | None = None
    """The longest one run may take. None: no cap."""
    max_tokens_total: int | None = None
    """The most tokens (read and written, over every model call) one run may use. None: no cap."""
    a2a: str | None = None
    """The id of the ``a2a`` connection a remote agent is reached by. None: the platform runs the agent."""
    effort: str | None = None
    """How hard the model thinks, as ``low``. None: the model's own default. A run is given its job's: no part of what
    is deployed, so ``content_hash`` leaves it out."""

    @property
    def provider(self) -> str:
        """The ``provider`` of ``provider:model``."""
        return self.model.partition(":")[0]

    @property
    def prompt(self) -> str:
        """The merged prompt: ``base_prompt``, then ``extra_prompt``."""
        return "\n\n".join(part for part in (self.base_prompt, self.extra_prompt) if part)

    @property
    def connections_json(self) -> dict[str, str | list[str]]:
        """``connections`` as ``agent.yaml`` writes it."""
        return {name: "read" if use == "read" else list(use) for name, use in self.connections.items()}

    @property
    def content_hash(self) -> str:
        """A hash of what the agent does. A deployment records it; a draft whose hash differs has changed since.

        It covers everything an eval or a run depends on and nothing else: not the cases, not the folder.
        """
        document: dict[str, Any] = {
            "description": self.description,
            "extends": self.extends,
            "model": self.model,
            "prompt": self.prompt,
            "tools": list(self.tools),
            "tools_source": self.tools_source,
            "outcomes": list(self.outcomes),
            "max_steps": self.max_steps,
        }
        # Only what an agent sets: a deployment made before these keys existed keeps its hash.
        document |= {
            name: value
            for name, value in (
                ("workspace", self.workspace if self.workspace != "none" else None),
                ("key", self.key),
                ("connections", self.connections_json or None),
                ("timeout_minutes", self.timeout_minutes),
                ("max_tokens_total", self.max_tokens_total),
                ("a2a", self.a2a),
            )
            if value is not None
        }
        text: str = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(text.encode()).hexdigest()


def connections_from(declared: Mapping[str, Any]) -> dict[str, ConnectionTools]:
    """``connections`` as ``agent.yaml`` and a deployment write it, already checked by the schema."""
    return {name: "read" if use == "read" else tuple(use) for name, use in declared.items()}


@dataclass(frozen=True, slots=True)
class AgentProblem:
    """Something wrong with one agent's folder. The agent is not loaded; the others still are."""

    agent: str
    message: str

    def __str__(self) -> str:
        return self.message


@dataclass(frozen=True, slots=True)
class AgentSet:
    agents: Mapping[str, AgentSpec] = field(default_factory=dict)
    problems: tuple[AgentProblem, ...] = ()

    def get(self, name: str) -> AgentSpec:
        try:
            return self.agents[name]
        except KeyError:
            broken: list[str] = [problem.message for problem in self.problems if problem.agent == name]
            if broken:
                raise AgentNotFoundError(f'agent "{name}" has problems:\n  ' + "\n  ".join(broken)) from None
            known: str = ", ".join(self.agents) or "none"
            raise AgentNotFoundError(f'no agent is named "{name}". Agents: {known}') from None
