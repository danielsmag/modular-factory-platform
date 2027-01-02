"""``mfactory-worker``: the compose file's worker service. Runs until it is stopped."""

import contextlib
import logging
import os
import signal
import socket
import sys
import tempfile
import threading
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from types import FrameType

from mfactory.sdk.connections import use_resolver
from mfactory_agents import AgentLoader, AgentSpec
from mfactory_agents.langgraph_runner import LangGraphRunner
from mfactory_agents.policies import load_policies
from mfactory_agents.policy_view import PolicyReport
from mfactory_agents.store import AgentStore, agent_store_state
from mfactory_connections import GitHubConnectionTokens, ModelKey, ModelKeys, SdkConnections, connections_state
from mfactory_connections.a2a import SdkA2AClient
from mfactory_core.budgets import Budgets, budget_store
from mfactory_core.errors import FactoryError
from mfactory_core.github import HttpGitHubClient
from mfactory_core.home import PlatformSettings, find_home, load_platform_settings
from mfactory_core.home_source import build_home_source, github_tokens
from mfactory_core.jobs import JobActions, JobService, JobStore, job_store_state
from mfactory_core.jobs.proposals import Directory, Place
from mfactory_core.planner import (
    Findings,
    MessageSource,
    PlannerStore,
    Scans,
    Tasks,
    asker,
    finding_row,
    finding_store,
    planner_store,
    task_store,
)
from mfactory_core.pricing import PriceBook
from mfactory_core.projects import build_project_loader
from mfactory_core.projects.connections import GITHUB_ROLE, ProjectConnections
from mfactory_core.projects.loader import FOLDER, ProjectLoader
from mfactory_core.reads import FactoryReads
from mfactory_core.users import Desks, People, UserStore, Viewer, user_store_state
from mfactory_worker.agent_connections import AgentConnections
from mfactory_worker.answers import Answerer
from mfactory_worker.checks_step import ChecksStep
from mfactory_worker.jobs_step import JobsStep
from mfactory_worker.otel import OtelExport, otel_export
from mfactory_worker.planner import Planner
from mfactory_worker.remote_step import RemoteStep
from mfactory_worker.sandbox_client import SandboxClient
from mfactory_worker.worker import Worker
from mfactory_worker.workspace_runs import HomeSubscriptions, WorkspaceRuns

SANDBOX_TOKEN_ENV = "MFACTORY_SANDBOX_TOKEN"


def directory(home: Path, projects: ProjectLoader, users: UserStore) -> Directory:
    """The followed projects and the teams, as they are now."""
    found = projects.load(home / FOLDER, home).subscriptions.values()
    places = tuple(Place(s.name, s.repo, s.description, s.team) for s in found)
    return Directory(places, tuple(users.teams()))


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    jobs, deployments = job_store_state(os.environ), agent_store_state(os.environ)
    if jobs.store is None or deployments.store is None:
        print(f"Error: {jobs.error or deployments.error}", file=sys.stderr)
        return 1
    store: JobStore = jobs.store
    agents: AgentStore = deployments.store
    try:
        home: Path = find_home(Path.cwd(), os.environ)
        settings: PlatformSettings = load_platform_settings(home, os.environ)
    except FactoryError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    connections = connections_state(home, os.environ)
    keys = ModelKeys(connections, os.environ)
    find_connection = SdkConnections(connections)
    use_resolver(find_connection)  # Connection.get in an agent's tools.py reads these connections
    projects = build_project_loader(home)
    named = ProjectConnections(home, projects)
    tokens = GitHubConnectionTokens(connections, conn_id_for=lambda repo: named.for_repo(repo, GITHUB_ROLE))
    github = HttpGitHubClient(settings.github.api_url, github_tokens(os.environ, settings.github.api_url, tokens))
    users = user_store_state(os.environ).store if settings.auth.login else None
    source = build_home_source(home, os.environ, connection=tokens)
    jobs_step = JobsStep(
        source.pipeline,
        None if users is None else lambda: {team.slug for team in users.teams()},
    )
    token: str = os.environ.get(SANDBOX_TOKEN_ENV, "")
    sandbox: SandboxClient | None = (
        SandboxClient(
            settings.sandbox.url,
            token,
            command_timeout_seconds=settings.sandbox.command_timeout_seconds,
            output_kb=settings.sandbox.output_kb,
        )
        if token
        else None
    )
    subscriptions = HomeSubscriptions(home, projects)
    workspaces = WorkspaceRuns(
        sandbox,
        github,
        github,
        subscriptions,
        store,
        workspace_hours=settings.sandbox.workspace_hours,
        public_url=settings.issues.public_url,
    )
    agent_connections = AgentConnections(find_connection, subscriptions, github.is_private, store)
    assert jobs.traces is not None and jobs.questions is not None  # set with the store
    remote_step = RemoteStep(
        SdkA2AClient(), find_connection, subscriptions, jobs.traces, agent_connections.mark, lambda: datetime.now(UTC)
    )
    export: OtelExport | None = otel_export(os.environ, content=settings.trace.otlp_content)
    stop = threading.Event()

    def stop_after_this_job(signum: int, frame: FrameType | None) -> None:
        stop.set()

    people: People | None = None if users is None else People(users)
    desks: Desks | None = None if users is None else Desks(users, lambda: source.project_teams() or {})
    asked_jobs = JobService(source, jobs)
    budgets = Budgets(budget_store(os.environ), lambda: source.project_teams() or {})
    findings = Findings(finding_store(os.environ), asked_jobs, partial(JobActions, asked_jobs, people))

    def reads(viewer: Viewer) -> FactoryReads:
        """What the planner reads for someone, as the API's MCP tools do."""
        ids: list[str] = []
        with contextlib.suppress(FactoryError):  # the connections page says why
            ids = [row["conn_id"] for row in connections.rows()]
        report = PolicyReport(home, AgentLoader(), settings.policies.mode, ids)
        return FactoryReads(
            source,
            asked_jobs,
            desks,
            connections.rows,
            report.listing,
            viewer,
            lambda viewer: [finding_row(seen) for seen in findings.seen_by(viewer)],
            budgets,
        )

    def model_key(agent: AgentSpec) -> ModelKey | None:
        return keys.find(agent.provider, agent.key)

    signal.signal(signal.SIGTERM, stop_after_this_job)
    signal.signal(signal.SIGINT, stop_after_this_job)
    name: str = f"{socket.gethostname()}:{os.getpid()}"
    try:
        with tempfile.TemporaryDirectory(prefix="mfactory-agents-") as snapshots:
            worker = Worker(
                name,
                store,
                agents,
                AgentLoader(),
                LangGraphRunner(keys=model_key),
                os.environ,
                Path(snapshots),
                keys=keys,
                project_key=named.for_project,
                workspaces=workspaces,
                traces=jobs.traces,
                prices=PriceBook(settings.prices),
                export=export,
                jobs_step=jobs_step,
                connections=agent_connections,
                directory=None if users is None else lambda: directory(home, projects, users),
                policies=lambda: load_policies(home, settings.policies.mode),
                project_team=lambda project: subscriptions.get(project).team,
                remote_step=remote_step,
                budgets=budgets,
                checks_step=ChecksStep(github, subscriptions, workspaces),
            )
            answerer = Answerer(
                name,
                jobs.questions,
                store,
                jobs.traces,
                agents,
                AgentLoader(),
                LangGraphRunner(keys=model_key),
                os.environ,
                Path(snapshots) / "answers",
                keys,
                named.for_project,
                PriceBook(settings.prices),
                budgets=budgets,
            )
            threads = [threading.Thread(target=answerer.run_forever, args=(stop,), name="answers")]
            messages: PlannerStore | None = planner_store(os.environ) if settings.planner.enabled else None
            if messages is not None:
                sources: tuple[MessageSource, ...] = ("chat", "mcp", "scan", "task")
                for asked in sources:
                    planner = Planner(
                        name,
                        messages,
                        lambda username: asker(people, source.project_teams(), username),
                        reads,
                        lambda viewer, message: JobActions(asked_jobs, people, viewer, "planner", message),
                        asked_jobs,
                        agents,
                        AgentLoader(),
                        LangGraphRunner(keys=model_key),
                        os.environ,
                        Path(snapshots) / f"planner-{asked}",
                        keys,
                        Scans(messages, asked_jobs, settings.planner.scan_minutes),
                        findings,
                        Tasks(task_store(os.environ), people, settings.planner.max_tasks),
                        asked,
                        PriceBook(settings.prices),
                        policies=lambda: load_policies(home, settings.policies.mode),
                        budgets=budgets,
                    )
                    threads.append(
                        threading.Thread(target=planner.run_forever, args=(stop,), name=f"planner-{asked}")
                    )
            log = logging.getLogger("mfactory.worker")
            log.info("%s is waiting for jobs", name)
            if sandbox is None:
                log.warning("%s is not set: agents that work on a project's files will wait", SANDBOX_TOKEN_ENV)
            for thread in threads:
                thread.start()
            try:
                worker.run_forever(stop)
            finally:  # also when the loop failed: the process must end, and the snapshots are still in use
                stop.set()
                for thread in threads:
                    thread.join()
    except FactoryError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    finally:
        if export is not None:
            export.shutdown()  # sends what is still waiting
    return 0


if __name__ == "__main__":
    sys.exit(main())
