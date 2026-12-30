"""Reading a maintainer's reply: which of a step's outcomes do their own words mean?

``ReplyReader`` is what the scheduler asks. ``AgentReplyReader`` asks a model, with the ``read-reply`` agent: the
deployed one, else the platform's default. The model only names one of the outcomes the step takes, or says it cannot
tell; it has no tools, and the engine checks the outcome again.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Final, Protocol

from mfactory_agents import AgentLoader, AgentResult, AgentRunner, AgentSpec
from mfactory_agents.model import AgentError, AgentNotFoundError
from mfactory_agents.snapshot import running_agent
from mfactory_agents.store import AgentStore
from mfactory_connections import ModelKeys, advice, needs_key

log = logging.getLogger("mfactory.scheduler")

AGENT: Final = "read-reply"
UNCLEAR: Final = "UNCLEAR"
MAX_REPLY_CHARS: Final = 20_000


@dataclass(frozen=True, slots=True)
class Reading:
    """What a reply means."""

    outcome: str | None
    """One of the outcomes asked about, or None when the reply does not say."""
    said: str = ""
    """For None: what to tell the person who wrote it."""


class ReplyReader(Protocol):
    def read(self, project: str, ask: str, takes: Mapping[str, str], text: str) -> Reading:
        """Which of ``takes`` (each outcome, and the step it leads to) ``text`` means. Raises FactoryError when it
        cannot be read now, to be tried again."""
        ...


class AgentReplyReader:
    """Adapter: ``ReplyReader`` over the ``read-reply`` agent."""

    def __init__(
        self,
        runner: AgentRunner,
        loader: AgentLoader,
        deployments: AgentStore,
        snapshots: Path,
        keys: ModelKeys,
        project_key: Callable[[str, str], str | None],
    ) -> None:
        """``project_key`` gives the connection a project names for a provider, as the worker is given it."""
        self._runner = runner
        self._loader = loader
        self._deployments = deployments
        self._snapshots = snapshots
        self._keys = keys
        self._project_key = project_key

    def read(self, project: str, ask: str, takes: Mapping[str, str], text: str) -> Reading:
        agent: AgentSpec = self._agent()
        agent = replace(agent, key=agent.key or self._project_key(project, agent.provider), outcomes=(*takes, UNCLEAR))
        if needs_key(agent.provider) and self._keys.find(agent.provider, agent.key) is None:
            return Reading(None, f"No model can read this reply: {advice(agent.provider)}.")
        leads: str = ", ".join(f"{outcome} (goes on to {to})" for outcome, to in takes.items())
        given: str = f"The job waits for: {ask}\nOutcomes: {leads}\n\nThe reply:\n{text[:MAX_REPLY_CHARS]}"
        try:
            result: AgentResult = self._runner.run(agent, given)
        except AgentError:
            raise
        except Exception as e:  # a model or the network can raise anything
            raise AgentError(f"{AGENT} failed: {type(e).__name__}: {e}") from e
        log.info("read a reply with %s: %s, %d tokens", agent.model, result.outcome, result.usage.total)
        if result.outcome in takes:
            return Reading(result.outcome)
        lines: list[str] = result.text.strip().splitlines()
        said: str = "\n".join(line for line in lines if not line.strip().strip("*_`").startswith("OUTCOME:"))
        return Reading(None, said.strip())

    def _agent(self) -> AgentSpec:
        agent: AgentSpec | None = running_agent(AGENT, self._deployments, self._loader, self._snapshots)
        if agent is None:
            raise AgentNotFoundError(f'no agent is named "{AGENT}"')
        return agent
