"""The systems a job's agent may use besides the project's files: the connections its ``agent.yaml`` names.

An agent that read Slack or a private repository can repeat it in its answer, and a later agent can repeat that. So
before the first such run on a job whose repository is public, the job is marked (``Job.private_text``), and from then
on nothing its agents write is put on GitHub by the platform.
"""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace

from mfactory_agents.mcp_tools import FindConnection, ToolsUnavailableError, connection_tools, server_of
from mfactory_agents.model import AgentSpec
from mfactory_agents.runner import AgentTool
from mfactory_core.errors import FactoryError
from mfactory_core.jobs import Job, JobStore

log = logging.getLogger("mfactory.worker")


class AgentConnections:
    """``find`` looks a connection up by id. ``is_private`` says whether a project's repository is."""

    def __init__(self, find: FindConnection, is_private: Callable[[str], bool], jobs: JobStore) -> None:
        self._find = find
        self._is_private = is_private
        self._jobs = jobs

    @contextmanager
    def open(self, agent: AgentSpec) -> Iterator[list[AgentTool]]:
        """The tools of the agent's connections, for one run. Raises ToolsUnavailableError."""
        with connection_tools(agent.connections, self._find) as tools:
            yield [*tools]

    def secrets(self, agent: AgentSpec) -> list[str]:
        """What the run's trace must not keep."""
        found: list[str] = []
        for conn_id in agent.connections:
            try:
                found += server_of(conn_id, self._find).secrets
            except ToolsUnavailableError:  # the step waits for it, and says why
                continue
        return found

    def mark(self, job: Job, parent: Job | None) -> Job:
        """``job``, marked when its repository is public. Its parent is given what a sub job writes, so it too."""
        if parent is not None and not parent.private_text and self._is_public(parent):
            self._jobs.keep_text_private(parent.id)
        if job.private_text or not self._is_public(job):
            return job
        self._jobs.keep_text_private(job.id)
        return replace(job, private_text=True)

    def _is_public(self, job: Job) -> bool:
        try:
            return not self._is_private(job.project)
        except FactoryError as e:  # not known: as if it were public
            log.warning("job %s: cannot tell whether %s's repository is private: %s", job.id, job.project, e)
            return True
