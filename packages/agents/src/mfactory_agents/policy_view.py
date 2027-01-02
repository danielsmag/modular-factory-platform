"""The policies as a page shows them: what each says, what it means for one agent, and what looks wrong in them.

With no conditions on a call's arguments this is worked out from the files, with no run. What depends on the job (its
team, pipe or project) is said as such.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Final

from mfactory_agents.loader import AgentLoader
from mfactory_agents.model import AgentSpec
from mfactory_agents.policies import Entry, Mode, Policy, read_policies
from mfactory_agents.runner import REMOTE_PREFIX, remote_tool, tool_name
from mfactory_agents.workspace_tools import READ_ONLY_TOOLS, READING_ACCESS_TOOLS, WRITING_ACCESS_TOOLS
from mfactory_core.planner import AGENT as PLANNER
from mfactory_core.planner import TOOLS as PLANNER_TOOLS

_WILD: Final = "*?["


@dataclass(frozen=True, slots=True)
class _Tool:
    name: str
    """As the model sees it. ``<connection id>__*`` stands for the read-only tools of a connection."""
    writing: bool | None
    """None: only the connection's server knows."""
    connection: str = ""


def _tools_of(agent: AgentSpec) -> list[_Tool]:
    if agent.name == PLANNER:  # the platform gives it its tools, and leaves out what a home adds
        return [_Tool(name, change) for name, change in PLANNER_TOOLS.items()]
    found: list[_Tool] = [_Tool(name, True) for name in agent.tools]
    if agent.workspace != "none":
        given = READING_ACCESS_TOOLS if agent.workspace == "read" else WRITING_ACCESS_TOOLS
        found += [_Tool(name, name not in READ_ONLY_TOOLS) for name in given]
    for conn_id, use in agent.connections.items():
        if use == "read":
            found.append(_Tool(f"{conn_id}__*", False, conn_id))
        else:
            found += [_Tool(tool_name(conn_id, name), None, conn_id) for name in use]
    if agent.a2a is not None:
        found.append(_Tool(remote_tool(agent.a2a), True))
    return found


def _about(policy: Policy, agent: str) -> bool:
    return agent not in policy.excepted and (policy.agents is None or agent in policy.agents)


def _where(policy: Policy) -> str:
    """Which jobs the policy is for, "" for every job."""
    parts: list[str] = []
    if policy.teams:
        parts.append(f"the {' or '.join(sorted(policy.teams))} team's jobs")
    if policy.pipes:
        parts.append(f"the {' or '.join(sorted(policy.pipes))} pipe")
    if policy.projects:
        parts.append(f"the project {' or '.join(sorted(policy.projects))}")
    return " and ".join(parts)


def _matches(entries: Iterable[Entry], tool: _Tool) -> bool:
    return any(entry.matches(tool.name, tool.writing is not False) for entry in entries)


def _refusals(policy: Policy, tool: _Tool) -> str | None:
    """What of the tool the policy forbids: "" all of it, or words for the part. None: nothing."""
    if _matches(policy.forbid, tool):
        if tool.writing is None and not any(entry.matches(tool.name, False) for entry in policy.forbid):
            return "if it can change something"
        return ""
    if tool.name.endswith("__*"):  # some of the connection's tools may be named one by one
        prefix: str = tool.name.removesuffix("*")
        if any(pattern.startswith(prefix) for entry in policy.forbid for pattern in entry.tools):
            return "some of its tools"
    return None


def agent_tools(policies: list[Policy], agent: AgentSpec) -> list[dict[str, Any]]:
    """Each tool the agent has, with what the policies that are on say of it.

    ``status`` is ``allowed``; ``refused``, on every job; ``no-permit``, no policy permits it; or ``some-jobs``, only a
    policy attached to some jobs permits it. ``notes`` are the policies that refuse part of it, or only on some jobs,
    or only say so (``mode: log``).
    """
    applying: list[Policy] = [p for p in policies if p.enabled and _about(p, agent.name)]
    rows: list[dict[str, Any]] = []
    for tool in _tools_of(agent):
        refused_by: list[str] = []
        notes: list[dict[str, Any]] = []
        for policy in applying:
            part: str | None = _refusals(policy, tool)
            if part is None:
                continue
            where: str = _where(policy)
            if not part and not where and policy.mode == "enforce":
                refused_by.append(policy.name)
            else:
                notes.append({"policy": policy.name, "where": where, "part": part, "log": policy.mode == "log"})
        permitting: list[Policy] = [p for p in applying if _matches(p.permit, tool)]
        status: str = "allowed"
        if refused_by:
            status = "refused"
        elif not permitting:
            status = "no-permit"
        elif all(_where(p) for p in permitting):
            status = "some-jobs"
        rows.append({"tool": tool.name, "status": status, "refused_by": refused_by, "notes": notes})
    return rows


def _known_tools(agents: Iterable[AgentSpec]) -> tuple[set[str], set[str]]:
    """Every tool name the home's agents have, and the connections whose tools only their server names."""
    names: set[str] = set(WRITING_ACCESS_TOOLS)
    open_ended: set[str] = set()
    for agent in agents:
        for tool in _tools_of(agent):
            if tool.name.endswith("__*"):
                open_ended.add(tool.connection)
            else:
                names.add(tool.name)
    return names, open_ended


def _unknown(policies: list[Policy], agents: list[AgentSpec], connections: set[str]) -> list[str]:
    """Names in the policies that match nothing: a misspelled tool refuses nothing, and says nothing."""
    names, open_ended = _known_tools(agents)
    known_agents: set[str] = {agent.name for agent in agents}
    used: set[str] = {REMOTE_PREFIX} | connections | {conn_id for agent in agents for conn_id in agent.connections}
    problems: list[str] = []
    for policy in policies:
        label: str = f"policies/{policy.name}"
        for name in sorted(((policy.agents or frozenset()) | policy.excepted) - known_agents):
            problems.append(f'{label}: there is no agent "{name}"')
        for entry in (*policy.permit, *policy.forbid):
            for pattern in (*entry.tools, *entry.excepted):
                connection, separator, _ = pattern.partition("__")
                if separator and not any(c in connection for c in _WILD):
                    if connection not in used:
                        problems.append(f'{label}: "{pattern}" names no connection')
                        continue
                    if connection in open_ended:  # its server's tools are not known here
                        continue
                if pattern == "*" or "__" in pattern and any(c in connection for c in _WILD):
                    continue
                if not any(fnmatchcase(name, pattern) for name in names):
                    problems.append(f'{label}: no agent has a tool "{pattern}"')
    return list(dict.fromkeys(problems))


def policy_row(policy: Policy, agents: Iterable[AgentSpec]) -> dict[str, Any]:
    def entries(found: tuple[Entry, ...]) -> list[dict[str, Any]]:
        return [{"tools": list(e.tools), "except": list(e.excepted), "writing": e.writing} for e in found]

    def names(found: frozenset[str] | None) -> list[str] | None:
        return None if found is None else sorted(found)

    return {
        "name": policy.name,
        "description": policy.description,
        "enabled": policy.enabled,
        "mode": policy.mode,
        "agents": names(policy.agents),
        "except": sorted(policy.excepted),
        "teams": names(policy.teams),
        "pipes": names(policy.pipes),
        "projects": names(policy.projects),
        "permit": entries(policy.permit),
        "forbid": entries(policy.forbid),
        "matches": sum(1 for agent in agents if _about(policy, agent.name)),
        # A project names its pipes, so a policy attached by nothing else can be left by renaming one.
        "pipes_only": bool(policy.pipes) and not (policy.teams or policy.projects or policy.agents),
    }


class PolicyReport:
    """Reads the home's policies and agents anew at each question, so an edit shows at once."""

    def __init__(
        self, home: Path | None, loader: AgentLoader, mode: Mode, connections: Iterable[str] = ()
    ) -> None:
        self._home = home
        self._loader = loader
        self._mode = mode
        self._connections = set(connections)

    def broken(self) -> list[str]:
        """The files that cannot be read. While there is one, no agent step runs."""
        return [] if self._home is None else read_policies(self._home)[1]

    def listing(self) -> dict[str, Any]:
        found, broken = read_policies(self._home) if self._home is not None else ([], [])
        agents: list[AgentSpec] = list(self._loader.load(self._home).agents.values())
        return {
            "folder": self._home is not None and (self._home / "policies").exists(),
            "mode": self._mode,
            "policies": [policy_row(policy, agents) for policy in found],
            "problems": broken + _unknown(found, agents, self._connections),
        }

    def agent(self, name: str) -> dict[str, Any]:
        """Raises AgentNotFoundError."""
        agent: AgentSpec = self._loader.load(self._home).get(name)
        found, broken = read_policies(self._home) if self._home is not None else ([], [])
        folder: bool = self._home is not None and (self._home / "policies").exists()
        return {
            "folder": folder,
            "mode": self._mode,
            "policies": [p.name for p in found if p.enabled and _about(p, name)],
            "tools": agent_tools(found, agent) if folder else [],
            "problems": broken,
        }
