"""The systems a job's agent may use besides the project's files: the connections its ``agent.yaml`` names.

``github`` there is the GitHub connection of the job's project, else ``github_default``. A GitHub App connection gives
the agent a token of its own, which only reads, and only the job's repository (ADR 0026): the request is written by
anyone who can open an issue.

An agent that read Slack or a private repository can repeat it in its answer, and a later agent can repeat that. So
before the first such run on a job whose repository is public, the job is marked (``Job.private_text``), and from then
on nothing its agents write is put on GitHub by the platform.
"""

import logging
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Final

from mfactory.sdk import Connection
from mfactory_agents.mcp_tools import (
    FindConnection,
    ServerOf,
    ToolsUnavailableError,
    connection_tools,
    resolve,
    servers_from,
)
from mfactory_agents.model import AgentSpec, ConnectionTools
from mfactory_agents.runner import AgentTool
from mfactory_connections import GITHUB_CONNECTION, GitHubAppTokens
from mfactory_core.errors import FactoryError
from mfactory_core.jobs import Job, JobStore
from mfactory_core.mcp_server import GITHUB_API_URL, McpServer, github_server
from mfactory_worker.workspace_runs import Subscriptions

log = logging.getLogger("mfactory.worker")

PROJECT_GITHUB: Final = "github"
"""The name in ``agent.yaml`` for the GitHub connection of the job's project."""

type AppToken = Callable[[Mapping[str, str], str], str]
"""A token that only reads one repository, from a ``github_app`` connection's values and ``owner/name``."""


def app_token(values: Mapping[str, str], repo: str) -> str:
    api: str = values.get("api_url", "").rstrip("/") or GITHUB_API_URL
    return GitHubAppTokens(values["app_id"], values["private_key"], api).narrow_token(repo)


@dataclass(frozen=True, slots=True)
class Connected:
    """What one run is given of the agent's connections."""

    tools: tuple[AgentTool, ...] = ()
    secrets: tuple[str, ...] = ()
    """What the run's trace must not keep."""


class AgentConnections:
    """``find`` looks a connection up by id. ``subscriptions`` are the followed projects, and ``is_private`` says
    whether a repository is."""

    def __init__(
        self,
        find: FindConnection,
        subscriptions: Subscriptions,
        is_private: Callable[[str], bool],
        jobs: JobStore,
        app_token: AppToken = app_token,
    ) -> None:
        self._find = find
        self._subscriptions = subscriptions
        self._is_private = is_private
        self._jobs = jobs
        self._app_token = app_token

    @contextmanager
    def open(self, job: Job, agent: AgentSpec) -> Iterator[Connected]:
        """The tools of the agent's connections, for one run on ``job``. Raises ToolsUnavailableError."""
        servers = resolve(agent.connections, lambda name, use: self.server(job, name, use))
        with connection_tools(servers) as tools:
            yield Connected(tuple(tools), tuple(secret for server, _ in servers for secret in server.secrets))

    def server(self, job: Job, name: str, use: ConnectionTools) -> McpServer:
        """The server ``name`` stands for, for a run on ``job``. Raises ToolsUnavailableError."""
        try:
            return self._server(job, name, use)
        except ToolsUnavailableError:
            raise
        except Exception as e:  # the home, a store or GitHub: none of their errors may end the worker
            raise ToolsUnavailableError(f'cannot use the connection "{name}": {e}') from e

    def _server(self, job: Job, name: str, use: ConnectionTools) -> McpServer:
        found: Connection = self._find(self._github_of(job) if name == PROJECT_GITHUB else name)
        stored: ServerOf = servers_from(lambda _: found)
        if found.conn_type not in ("github", "github_app"):
            return stored(name, use)
        repo: str = self._subscriptions.get(job.project).repo
        if found.conn_type == "github":
            server: McpServer = stored(name, use)
        else:
            token: str = self._app_token(found.values, repo)
            server = github_server(name, token, read=use == "read", reads_only=True)
        # Its tools take an owner and a repository, which nothing in the agent's input says.
        return replace(server, note=f"The job's repository is {repo}.")

    def mark(self, job: Job, parent: Job | None) -> Job:
        """``job``, marked when its repository is public. Its parent is given what a sub job writes, so it too."""
        if parent is not None and not parent.private_text and self._is_public(parent):
            self._jobs.keep_text_private(parent.id)
        if job.private_text or not self._is_public(job):
            return job
        self._jobs.keep_text_private(job.id)
        return replace(job, private_text=True)

    def _github_of(self, job: Job) -> str:
        return self._subscriptions.get(job.project).connections.get(PROJECT_GITHUB) or GITHUB_CONNECTION

    def _is_public(self, job: Job) -> bool:
        try:
            return not self._is_private(self._subscriptions.get(job.project).repo)
        except FactoryError as e:  # not known: as if it were public
            log.warning("job %s: cannot tell whether %s's repository is private: %s", job.key, job.project, e)
            return True
