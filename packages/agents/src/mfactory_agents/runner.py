"""Running one agent on one input. What does the running is behind ``AgentRunner``.

``LangGraphRunner`` (``langgraph_runner.py``) is the one implementation. This module needs no LangGraph:
it holds the protocol, the result, and the two small rules every runner shares: how an agent says its
outcome, and which environment variable each model provider needs.
"""

import hashlib
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Protocol

from mfactory_agents.model import AgentSpec
from mfactory_agents.policies import ToolGuard
from mfactory_core.usage import TokenUsage

PROVIDER_KEYS: Final[Mapping[str, str]] = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}
"""The environment variable each ``provider:`` prefix of a model needs. Keys never go in ``agent.yaml``."""

MAX_NAME_CHARS: Final = 64
"""The longest tool name every model provider takes."""

REMOTE_PREFIX: Final = "a2a"

_OUTCOME_LINE: Final = re.compile(r"^OUTCOME:\s*([A-Z][A-Z0-9-]*)$")


@dataclass(frozen=True, slots=True)
class SchemaTool:
    """A tool known by a JSON schema of its arguments, not by a function's signature: one of another system."""

    name: str
    description: str
    schema: Mapping[str, Any]
    call: Callable[[Mapping[str, Any]], str]
    read_only: bool = False
    """Its server says it changes nothing."""


type AgentTool = Callable[..., object] | SchemaTool
"""What the model may call: a function with typed parameters and a docstring (as in ``tools.py``), or a tool with a
schema."""


@dataclass(frozen=True, slots=True)
class TextDelta:
    """The model wrote more of its answer in turn ``turn`` (a turn is one model call, counted from 0)."""

    turn: int
    text: str


@dataclass(frozen=True, slots=True)
class TextDone:
    """The model finished turn ``turn``: nothing more of it will come."""

    turn: int


@dataclass(frozen=True, slots=True)
class ToolStarted:
    """The model asked for a tool call; ``call_id`` pairs it with its ``ToolEnded``."""

    call_id: str
    name: str
    args: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class ToolEnded:
    call_id: str
    output: str
    error: bool = False


@dataclass(frozen=True, slots=True)
class TokensUsed:
    """The tokens used so far, over every model call."""

    usage: TokenUsage


@dataclass(frozen=True, slots=True)
class Noted:
    """Something about the run itself that a reader of its trace should know."""

    text: str


type RunEvent = TextDelta | TextDone | ToolStarted | ToolEnded | TokensUsed | Noted
type RunListener = Callable[[RunEvent], None]
"""Told what a run does while it does it, so a page can show it live. Called on the thread that runs the agent, so it
must be quick, and must not raise: a listener that fails does not stop the run."""


@dataclass(frozen=True, slots=True)
class ToolCall:
    name: str
    args: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AgentResult:
    text: str
    """The agent's final answer."""
    outcome: str | None
    """The ``OUTCOME:`` word the answer ends with, when it is one the agent declares."""
    tool_calls: tuple[ToolCall, ...] = ()
    """Every tool call of the run, in order."""
    usage: TokenUsage = field(default_factory=TokenUsage)
    """The tokens the run used, over every model call."""


class ModelCredentials(Protocol):
    """What a model's client is given besides its name: the API key, and an address other than the provider's own."""

    @property
    def api_key(self) -> str: ...

    @property
    def base_url(self) -> str:
        """Where the API is, such as a gateway or a local model. Empty: the provider's own address."""
        ...


type ModelKeys = Callable[[AgentSpec], ModelCredentials | None]
"""Finds the credentials for an agent's model, or None to leave it to the provider's own environment variable."""


class AgentRunner(Protocol):
    """Runs one agent on one input."""

    def run(
        self,
        agent: AgentSpec,
        text: str,
        tools: Sequence[AgentTool] = (),
        listener: RunListener | None = None,
        guard: ToolGuard | None = None,
    ) -> AgentResult:
        """Run ``agent`` on ``text``. ``tools`` are for this run only, on top of the agent's own: they are what gives
        a run a workspace to read, change and test. ``listener`` is told what the run does as it goes. ``guard`` is
        asked before each tool call, the agent's own tools' included; a call it refuses is not made, and the model is
        told why. Raises AgentError when the run fails or passes a cap of the agent.
        """
        ...


def tool_name(conn_id: str, name: str) -> str:
    """``jira__getIssue``: two systems can have a tool of one name. Kept to what every model provider takes."""
    full: str = re.sub(r"[^A-Za-z0-9_-]", "_", f"{conn_id}__{name}")
    if len(full) <= MAX_NAME_CHARS:
        return full
    return f"{full[: MAX_NAME_CHARS - 9]}_{hashlib.sha256(full.encode()).hexdigest()[:8]}"


def remote_tool(conn_id: str) -> str:
    """What the policies call giving work to the remote agent of an ``a2a`` connection: ``a2a__ciso_agent``."""
    return tool_name(REMOTE_PREFIX, conn_id)


def system_prompt(agent: AgentSpec) -> str:
    """What the model is told: the agent's prompt, then how to end the answer when the agent has outcomes."""
    if not agent.outcomes:
        return agent.prompt
    words: str = ", ".join(agent.outcomes)
    ending: str = f"End your answer with a last line, `OUTCOME: <NAME>`, where <NAME> is exactly one of: {words}."
    return f"{agent.prompt}\n\n{ending}"


def parse_outcome(text: str, outcomes: Iterable[str]) -> str | None:
    """The word on the answer's last line, ``OUTCOME: <NAME>``, when it is one of ``outcomes``."""
    lines: list[str] = text.strip().splitlines()
    if not lines:
        return None
    match: re.Match[str] | None = _OUTCOME_LINE.match(lines[-1].strip().strip("*_`").strip())
    return match.group(1) if match and match.group(1) in set(outcomes) else None


def missing_keys(agents: Iterable[AgentSpec], env: Mapping[str, str]) -> list[str]:
    """The environment variables the agents' models need and ``env`` lacks, each named once."""
    needed: list[str] = [PROVIDER_KEYS[agent.provider] for agent in agents if agent.provider in PROVIDER_KEYS]
    return [key for key in dict.fromkeys(needed) if not env.get(key)]
