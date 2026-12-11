"""Running one agent on one input. What does the running is behind ``AgentRunner``.

``LangGraphRunner`` (``langgraph_runner.py``) is the one implementation. This module needs no LangGraph:
it holds the protocol, the result, and the two small rules every runner shares: how an agent says its
outcome, and which environment variable each model provider needs.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Protocol

from mfactory_agents.model import AgentSpec

PROVIDER_KEYS: Final[Mapping[str, str]] = {"anthropic": "ANTHROPIC_API_KEY"}
"""The environment variable each ``provider:`` prefix of a model needs. Keys never go in ``agent.yaml``."""
_OUTCOME_LINE: Final = re.compile(r"^OUTCOME:\s*([A-Z][A-Z0-9-]*)$")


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


class AgentRunner(Protocol):
    """Runs one agent on one input."""

    def run(self, agent: AgentSpec, text: str) -> AgentResult: ...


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
    needed: list[str] = [
        PROVIDER_KEYS[agent.model.partition(":")[0]]
        for agent in agents
        if agent.model.partition(":")[0] in PROVIDER_KEYS
    ]
    return [key for key in dict.fromkeys(needed) if not env.get(key)]
