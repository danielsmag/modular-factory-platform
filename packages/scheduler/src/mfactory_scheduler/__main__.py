"""``mfactory-scheduler``: the compose file's scheduler service. Runs until it is stopped."""

import logging
import os
import signal
import sys
import tempfile
import threading
from pathlib import Path
from types import FrameType

from mfactory_agents import AgentLoader, AgentSpec
from mfactory_agents.langgraph_runner import LangGraphRunner
from mfactory_agents.store import agent_store_state
from mfactory_connections import GitHubConnectionTokens, JiraConnectionTickets, ModelKey, ModelKeys, connections_state
from mfactory_core.errors import FactoryError
from mfactory_core.github import HttpGitHubClient
from mfactory_core.home import PlatformSettings, find_home, load_platform_settings
from mfactory_core.home_source import build_home_source, github_tokens
from mfactory_core.init import DATABASE_ENV
from mfactory_core.jobs import JobService, job_store_state
from mfactory_core.planner import PlannerStore, Scans, Tasks, planner_store, task_store
from mfactory_core.projects import FOLDER, build_project_loader
from mfactory_core.projects.connections import GITHUB_ROLE, ProjectConnections
from mfactory_core.users import People, user_store_state
from mfactory_scheduler.lock import AdvisoryLock
from mfactory_scheduler.replies import AgentReplyReader
from mfactory_scheduler.scheduler import Scheduler


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    state, deployments = job_store_state(os.environ), agent_store_state(os.environ)
    if state.store is None or deployments.store is None:
        print(f"Error: {state.error or deployments.error}", file=sys.stderr)
        return 1
    try:
        home: Path = find_home(Path.cwd(), os.environ)
        settings: PlatformSettings = load_platform_settings(home, os.environ)
    except FactoryError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    loader = build_project_loader(home)  # kept, so a Python project file is run again only when it changes
    named = ProjectConnections(home, loader)
    connections = connections_state(home, os.environ)
    tokens = GitHubConnectionTokens(connections, conn_id_for=lambda repo: named.for_repo(repo, GITHUB_ROLE))
    github = HttpGitHubClient(settings.github.api_url, github_tokens(os.environ, settings.github.api_url, tokens))
    keys = ModelKeys(connections, os.environ)

    def model_key(agent: AgentSpec) -> ModelKey | None:
        return keys.find(agent.provider, agent.key)

    snapshots = tempfile.TemporaryDirectory(prefix="mfactory-replies-")  # removed when the process ends
    reader = AgentReplyReader(
        LangGraphRunner(keys=model_key),
        AgentLoader(),
        deployments.store,
        Path(snapshots.name),
        keys,
        named.for_project,
    )
    users = user_store_state(os.environ).store if settings.auth.login else None
    jobs = JobService(build_home_source(home, os.environ, connection=tokens), state)
    messages: PlannerStore | None = planner_store(os.environ) if settings.planner.enabled else None
    people: People | None = None if users is None else People(users)
    scheduler = Scheduler(
        lambda: loader.load(home / FOLDER, home),
        github,
        jobs,
        reader,
        settings.issues.label,
        settings.issues.public_url,
        traces=state.traces,
        keep_days=settings.trace.keep_days,
        jira=JiraConnectionTickets(connections),
        jira_settings=settings.jira,
        people=people,
        authors=settings.issues.authors,
        scans=None if messages is None else Scans(messages, jobs, settings.planner.scan_minutes),
        tasks=None if messages is None else Tasks(task_store(os.environ), people, settings.planner.max_tasks),
    )
    if users is None and settings.issues.authors != "anyone":
        logging.getLogger("mfactory.scheduler").warning(
            "[issues] authors = %r is ignored: it needs [auth] login", settings.issues.authors
        )
    stop = threading.Event()

    def stop_now(signum: int, frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, stop_now)
    signal.signal(signal.SIGINT, stop_now)
    logging.getLogger("mfactory.scheduler").info(
        "following issues labelled %r every %d s", settings.issues.label, settings.refresh.seconds
    )
    scheduler.run_forever(stop, settings.refresh.seconds, AdvisoryLock(os.environ[DATABASE_ENV]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
