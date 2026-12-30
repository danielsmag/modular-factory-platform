"""Deploying an agent: a draft in the home becomes a numbered snapshot the running system uses.

Editing a file changes only the draft. The system keeps using the last deployed snapshot until the
developer deploys again, so a half-edited prompt never reaches a running job. ``status_of`` says whether
a draft still matches its snapshot: their content hashes are the same.

Deploy does not upload files. The API has the home mounted, so ``Deployer`` loads the draft itself.
The CLI and the web page's Deploy button both end here.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from mfactory_agents.loader import AgentLoader
from mfactory_agents.model import AgentError, AgentSet, AgentSpec
from mfactory_agents.store import AgentStore, Deployment, EvalRun

type AgentStatus = Literal["live", "changed", "not-deployed"]
"""``live``: a default, or a draft whose snapshot matches. ``changed``: edited since it was deployed."""


def status_of(agent: AgentSpec, deployed_hash: str | None) -> AgentStatus:
    """Where an agent stands. A default is always live; a draft is live only while it matches its latest snapshot."""
    if agent.kind == "default":
        return "live"
    if deployed_hash is None:
        return "not-deployed"
    return "live" if deployed_hash == agent.content_hash else "changed"


def spec_json(agent: AgentSpec) -> dict[str, Any]:
    """An agent's settings and merged prompt, as a deployment records them and the API shows them."""
    return {
        "name": agent.name,
        "kind": agent.kind,
        "description": agent.description,
        "extends": agent.extends,
        "model": agent.model,
        "base_prompt": agent.base_prompt,
        "extra_prompt": agent.extra_prompt,
        "tools": list(agent.tools),
        "outcomes": list(agent.outcomes),
        "max_steps": agent.max_steps,
        "workspace": agent.workspace,
        "key": agent.key,
        "connections": agent.connections_json,
        "timeout_minutes": agent.timeout_minutes,
        "max_tokens_total": agent.max_tokens_total,
        "a2a": agent.a2a,
        "source": agent.source,
    }


class DeployError(AgentError):
    """The agent cannot be deployed as it is. ``problems`` says what to fix, when there is a list."""

    def __init__(self, message: str, problems: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.problems: tuple[str, ...] = tuple(problems)


@dataclass(frozen=True, slots=True)
class DeployResult:
    deployment: Deployment
    changed: bool
    """False when the draft matched its latest snapshot, so nothing new was stored."""


class Deployer:
    """Loads a draft and stores it as the agent's next version."""

    def __init__(self, loader: AgentLoader, store: AgentStore) -> None:
        self._loader = loader
        self._store = store

    def deploy(self, home: Path | None, name: str, eval_run: int | None = None) -> DeployResult:
        """Deploy ``name``. ``eval_run`` is the run that vouches for it, when one was made.

        Raises AgentNotFoundError for an unknown name and DeployError for a draft with problems, a default,
        or an eval run that tested a different draft.
        """
        agents: AgentSet = self._loader.load(home)
        broken: list[str] = [problem.message for problem in agents.problems if problem.agent == name]
        if name not in agents.agents and broken:
            raise DeployError(f'"{name}" has problems, so it was not deployed', broken)
        agent: AgentSpec = agents.get(name)
        if agent.kind == "default":
            raise DeployError(f'"{name}" is a default agent, managed by the app: it is always live')
        history: list[Deployment] = self._store.deployments(name)
        if history and history[0].content_hash == agent.content_hash:
            return DeployResult(history[0], changed=False)
        if eval_run is not None:
            self._check_run(agent, eval_run)
        deployment: Deployment = self._store.deploy(
            name, agent.content_hash, spec_json(agent), self._loader.files(agent), eval_run
        )
        return DeployResult(deployment, changed=True)

    def _check_run(self, agent: AgentSpec, run_id: int) -> None:
        """An eval run may vouch only for the draft it ran: an edit since makes it stale."""
        run: EvalRun | None = self._store.run(run_id)
        if run is None:
            raise DeployError(f"there is no eval run {run_id}")
        if run.summary.agent != agent.name or run.summary.content_hash != agent.content_hash:
            raise DeployError(
                f'eval run {run_id} tested a different version of "{agent.name}" than the draft now in the home. '
                "Run the evals again"
            )
