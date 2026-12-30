"""A deployed snapshot, turned back into an agent that can run.

A deployment keeps the agent's merged settings (``spec_json``) and every file of its folder. ``agent_from_deployment``
rebuilds the ``AgentSpec`` from them and writes the files to a folder, so ``tools.py`` can be imported from there,
exactly as deployed. Nothing here reads the home: a draft edited since the deploy changes nothing a job runs.
"""

from datetime import datetime
from pathlib import Path

from mfactory_agents.loader import TOOLS_FILE, AgentLoader
from mfactory_agents.model import (
    DEFAULT_MAX_STEPS,
    DEFAULT_PASS_RATE,
    AgentError,
    AgentKind,
    AgentSpec,
    connections_from,
)
from mfactory_agents.store import AgentStore, Deployment


def running_agent(
    name: str, deployments: AgentStore, loader: AgentLoader, folder: Path, at: datetime | None = None
) -> AgentSpec | None:
    """The agent a job runs under ``name``: its latest deployment, else the default agent, else None. Never a draft.

    With ``at``, the latest deployment made by then. Raises AgentError for a damaged snapshot.
    """
    for deployment in deployments.deployments(name):  # newest first
        if at is None or deployment.deployed_at <= at:
            return agent_from_deployment(deployment, folder)
    return loader.load(None).agents.get(name)


def agent_from_deployment(deployment: Deployment, folder: Path) -> AgentSpec:
    """The agent as deployed, with its files written under ``folder``. Raises AgentError for a damaged snapshot.

    ``folder`` is shared by every snapshot: each one gets its own subfolder, named by name and content hash, which is
    written once and left as it is.
    """
    spec = deployment.spec
    try:
        agent: AgentSpec = AgentSpec(
            name=spec["name"],
            kind=_kind(spec["kind"]),
            description=spec["description"],
            model=spec["model"],
            base_prompt=spec["base_prompt"],
            extra_prompt=spec["extra_prompt"],
            tools=tuple(spec["tools"]),
            outcomes=tuple(spec["outcomes"]),
            max_steps=spec.get("max_steps", DEFAULT_MAX_STEPS),
            workspace=spec.get("workspace", "none"),
            key=spec.get("key"),
            connections=connections_from(spec.get("connections", {})),
            timeout_minutes=spec.get("timeout_minutes"),
            max_tokens_total=spec.get("max_tokens_total"),
            a2a=spec.get("a2a"),
            cases=(),
            pass_rate=DEFAULT_PASS_RATE,
            source=spec["source"],
            extends=spec.get("extends"),
            folder=folder / f"{deployment.name}-{deployment.content_hash[:12]}",
            tools_source=deployment.files.get(TOOLS_FILE, ""),
        )
    except KeyError as e:
        raise AgentError(f"{deployment.name} version {deployment.version}: the snapshot has no {e.args[0]}") from None
    if agent.content_hash != deployment.content_hash:
        raise AgentError(f"{deployment.name} version {deployment.version}: the snapshot does not match its hash")
    assert agent.folder is not None  # set above
    _write_files(agent.folder, deployment)
    return agent


def _kind(value: str) -> AgentKind:
    if value not in ("default", "extends", "custom", "remote"):
        raise AgentError(f'an agent cannot be of kind "{value}"')
    return value  # type: ignore[return-value]  # narrowed by the check above


def _write_files(folder: Path, deployment: Deployment) -> None:
    done: Path = folder / ".written"
    if done.exists():
        return
    root: Path = folder.resolve()
    for name, text in deployment.files.items():
        target: Path = (root / name).resolve()
        if not target.is_relative_to(root):
            raise AgentError(f'{deployment.name}: the snapshot has a file outside its folder: "{name}"')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    done.write_text(deployment.content_hash, encoding="utf-8")
