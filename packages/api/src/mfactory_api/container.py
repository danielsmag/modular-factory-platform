"""The composition root: a ``dependency-injector`` container that builds the object graph.

Providers say what is built from what. ``dashboard_source`` picks what the dashboard reads: the
projects a home repository follows (``MFACTORY_HOME``), one repository (``MFACTORY_API_REPO``), or an
empty workspace; a new job reads its project's pipe from the same source. ``agent_store`` is where
deployments and eval runs are kept, and ``job_store`` where jobs are: PostgreSQL when
``MFACTORY_DATABASE_URL`` is set, else a state that says why not. The MCP tools (``mfactory_mcp``) read the
same source and connections, so a tool and the page agree. Tests keep the graph and swap one provider:
``container.source.override(providers.Object(fake))``.
"""

import contextlib
from collections import abc
from collections.abc import Mapping
from functools import partial
from pathlib import Path
from typing import Any

from dependency_injector import containers, providers
from dependency_injector.providers import Callable, Dependency, Singleton
from fastapi import FastAPI
from fastapi.routing import APIRouter

from mfactory_agents import AgentLoader
from mfactory_agents.policy_view import PolicyReport
from mfactory_agents.store import AgentStoreState, agent_store_state
from mfactory_api.app import create_app
from mfactory_api.remote_cards import RemoteCards
from mfactory_api.routes.agents import agents_router
from mfactory_api.routes.audit import audit_router
from mfactory_api.routes.auth import auth_router
from mfactory_api.routes.budgets import budgets_router
from mfactory_api.routes.connections import connections_router
from mfactory_api.routes.dashboard import dashboard_router
from mfactory_api.routes.desks import desks_router
from mfactory_api.routes.guards import require_admin_to_write, require_user
from mfactory_api.routes.jobs import jobs_router
from mfactory_api.routes.people import people_router
from mfactory_api.routes.planner import planner_router
from mfactory_api.routes.policies import policies_router
from mfactory_api.routes.trackers import trackers_router
from mfactory_api.routes.v1 import v1_router
from mfactory_api.trace_hub import TraceHub
from mfactory_api.version import package_version
from mfactory_api.viewer import Viewers
from mfactory_connections import (
    ConnectionsError,
    ConnectionsState,
    GitHubConnectionTokens,
    JiraConnectionBoards,
    connections_state,
)
from mfactory_connections.a2a import SdkA2AClient
from mfactory_core import DashboardSource, EmptyDashboardSource, RepoDashboardSource, Settings
from mfactory_core.budgets import Budgets, budget_store
from mfactory_core.github import GitHubIssueFeed, HttpGitHubClient
from mfactory_core.home import AuthSettings, GitHubSettings, PlannerSettings, load_platform_settings
from mfactory_core.home_source import build_home_source, github_tokens
from mfactory_core.init import DATABASE_ENV
from mfactory_core.jobs import JobActions, JobService, JobStoreState, job_store_state
from mfactory_core.planner import (
    Findings,
    PlannerService,
    Scans,
    Tasks,
    finding_row,
    finding_store,
    planner_store,
    task_store,
)
from mfactory_core.projects import build_project_loader
from mfactory_core.projects.connections import GITHUB_ROLE, ProjectConnections
from mfactory_core.reads import FactoryReads
from mfactory_core.redact import Redactor, env_secrets
from mfactory_core.trackers import TrackerFeeds
from mfactory_core.users import (
    AuditLog,
    Auth,
    Desks,
    People,
    User,
    UserStoreState,
    Viewer,
    audit_log,
    user_store_state,
)
from mfactory_mcp import add_mcp


def github_connection_tokens(settings: Settings, connections: ConnectionsState) -> GitHubConnectionTokens:
    """The GitHub token for a repository: from the connection its project names, else ``github_default``."""
    home: Path | None = settings.home
    if home is None:
        return GitHubConnectionTokens(connections)
    named = ProjectConnections(home, build_project_loader(home))
    return GitHubConnectionTokens(connections, conn_id_for=lambda repo: named.for_repo(repo, GITHUB_ROLE))


def dashboard_source(settings: Settings, env: Mapping[str, str], github: GitHubConnectionTokens) -> DashboardSource:
    """The home repository ``MFACTORY_HOME`` names, else the repository ``MFACTORY_API_REPO`` names, else nothing."""
    if settings.home is not None:
        return build_home_source(settings.home, env, connection=github)
    if settings.repo is not None:
        return RepoDashboardSource(settings.repo, env)
    return EmptyDashboardSource()


def tracker_feeds(
    settings: Settings,
    env: Mapping[str, str],
    source: DashboardSource,
    github: GitHubConnectionTokens,
    connections: ConnectionsState,
) -> TrackerFeeds:
    """The Board's Jira and GitHub blocks: GitHub with the token the dashboard reads with, Jira from its connection."""
    home: Path | None = settings.home
    api_url: str = load_platform_settings(home, env).github.api_url if home else GitHubSettings().api_url
    client: GitHubIssueFeed = HttpGitHubClient(api_url, github_tokens(env, api_url, github))
    return TrackerFeeds(lambda project: source.repo(project), client, JiraConnectionBoards(connections))


def policy_report(
    settings: Settings, env: Mapping[str, str], loader: AgentLoader, connections: ConnectionsState
) -> abc.Callable[[], PolicyReport]:
    """The home's policies, read anew at each call with the mode ``platform.toml`` has now."""

    def report() -> PolicyReport:
        home: Path | None = settings.home
        mode = load_platform_settings(home, env).policies.mode if home else "enforce"
        ids: list[str] = []
        if connections.service is not None:
            with contextlib.suppress(ConnectionsError):  # the connections page says why
                ids = [item.connection.conn_id for item in connections.service.list()]
        return PolicyReport(home, loader, mode, ids)

    return report


def policy_problems(report: abc.Callable[[], PolicyReport]) -> abc.Callable[[], list[str]]:
    """The policy files that cannot be read, for the dashboard's banner."""
    return lambda: report().broken()


def reads_for(
    source: DashboardSource,
    jobs: JobService,
    desks: Desks | None,
    connections: ConnectionsState,
    policies: abc.Callable[[], PolicyReport],
    findings: Findings,
    budgets: Budgets,
) -> abc.Callable[[Viewer], FactoryReads]:
    """Called with who asks, it gives what they read, for the MCP tools."""

    def reads(viewer: Viewer) -> FactoryReads:
        return FactoryReads(
            source,
            jobs,
            desks,
            connections.rows,
            lambda: policies().listing(),
            viewer,
            lambda viewer: [finding_row(seen) for seen in findings.seen_by(viewer)],
            budgets,
        )

    return reads


def planner_for(settings: Settings, env: Mapping[str, str], redact: Redactor) -> PlannerService:
    """What people ask the planner. A worker answers it."""
    enabled: bool = load_platform_settings(settings.home, env).planner.enabled if settings.home else True
    return PlannerService(planner_store(env), enabled=enabled, redact=redact)


def scans_for(settings: Settings, env: Mapping[str, str], jobs: JobService) -> Scans | None:
    """How the planner's scans go. The scheduler asks for them, and a worker does them. None without a database."""
    messages = planner_store(env)
    planner = load_platform_settings(settings.home, env).planner if settings.home else PlannerSettings()
    return None if messages is None else Scans(messages, jobs, planner.scan_minutes)


def tasks_for(settings: Settings, env: Mapping[str, str], people: People | None, redact: Redactor) -> Tasks:
    """The questions people have the planner answer on a schedule. The scheduler asks them."""
    planner = load_platform_settings(settings.home, env).planner if settings.home else PlannerSettings()
    return Tasks(task_store(env), people, planner.max_tasks, redact)


def auth_for(settings: Settings, env: Mapping[str, str], users: UserStoreState) -> Auth | None:
    """Sign-in, or None when it is off: ``[auth] login`` is false, or there is no database to keep users in."""
    auth: AuthSettings = load_platform_settings(settings.home, env).auth if settings.home else AuthSettings()
    if not auth.login or users.store is None:
        return None
    return Auth(users.store, auth.session_days)


def people_for(auth: Auth | None, users: UserStoreState, audit: AuditLog) -> People | None:
    """Users and teams are managed only where people sign in."""
    return People(users.store, audit) if auth is not None and users.store is not None else None


def project_teams_of(source: DashboardSource) -> Mapping[str, str]:
    """Every project with its team, "" for none."""
    teams: Mapping[str, str] | None = source.project_teams()
    return teams if teams is not None else {str(row["id"]): "" for row in source.projects().projects}


def budgets_for(env: Mapping[str, str], source: DashboardSource) -> Budgets:
    return Budgets(budget_store(env), lambda: project_teams_of(source))


def desks_for(
    auth: Auth | None, users: UserStoreState, source: DashboardSource, audit: AuditLog
) -> Desks | None:
    """Job desks are managed only where people sign in."""
    if auth is None or users.store is None:
        return None
    return Desks(users.store, lambda: project_teams_of(source), audit)


def viewer_of(auth: Auth | None, viewers: Viewers) -> abc.Callable[[User], Viewer] | None:
    """What a user sees, for the MCP tools. None with sign-in off."""
    return None if auth is None else viewers.of_user


def token_user_of(auth: Auth | None) -> abc.Callable[[str], User | None] | None:
    """Whose an API token is, for /mcp. None with sign-in off, and then it needs none."""
    return None if auth is None else auth.user_of_token


def redactor_for(env: Mapping[str, str]) -> Redactor:
    return Redactor(env_secrets(env))


def trace_hub_for(env: Mapping[str, str]) -> TraceHub:
    """The hub that wakes a run's streams: it listens to the platform database, when there is one."""
    return TraceHub(env.get(DATABASE_ENV) or None)


class Container(containers.DeclarativeContainer):
    env: Dependency[Mapping[Any, Any]] = providers.Dependency(instance_of=Mapping)

    settings: Singleton[Settings] = providers.Singleton(Settings.from_env, env)
    connections: Singleton[ConnectionsState] = providers.Singleton(
        connections_state, home=settings.provided.home, env=env
    )
    github_connection: Singleton[GitHubConnectionTokens] = providers.Singleton(
        github_connection_tokens, settings=settings, connections=connections
    )
    source: Singleton[DashboardSource] = providers.Singleton(
        dashboard_source, settings=settings, env=env, github=github_connection
    )
    trackers: Singleton[TrackerFeeds] = providers.Singleton(
        tracker_feeds, settings=settings, env=env, source=source, github=github_connection, connections=connections
    )
    version: Callable[str] = providers.Callable(package_version)
    agent_loader: Singleton[AgentLoader] = providers.Singleton(AgentLoader)
    agent_store: Singleton[AgentStoreState] = providers.Singleton(agent_store_state, env=env)
    job_store: Singleton[JobStoreState] = providers.Singleton(job_store_state, env=env)

    user_store: Singleton[UserStoreState] = providers.Singleton(user_store_state, env=env)
    auth: Singleton[Auth | None] = providers.Singleton(auth_for, settings=settings, env=env, users=user_store)
    guard = providers.Singleton(require_user, auth=auth)

    audit: Singleton[AuditLog] = providers.Singleton(audit_log, env=env)
    audit_routes: Singleton[APIRouter] = providers.Singleton(audit_router, audit=audit)
    people: Singleton[People | None] = providers.Singleton(people_for, auth=auth, users=user_store, audit=audit)

    people_routes: Singleton[APIRouter] = providers.Singleton(people_router, people=people)
    desks: Singleton[Desks | None] = providers.Singleton(
        desks_for, auth=auth, users=user_store, source=source, audit=audit
    )
    desks_routes: Singleton[APIRouter] = providers.Singleton(desks_router, desks=desks)
    auth_routes: Singleton[APIRouter] = providers.Singleton(auth_router, auth=auth)
    viewers: Singleton[Viewers] = providers.Singleton(Viewers, people=people, source=source)
    trackers_routes: Singleton[APIRouter] = providers.Singleton(trackers_router, feeds=trackers, viewers=viewers)
    v1: Singleton[APIRouter] = providers.Singleton(v1_router, version=version)
    connections_routes: Singleton[APIRouter] = providers.Singleton(
        connections_router, state=connections, audit=audit
    )
    agents_routes: Singleton[APIRouter] = providers.Singleton(
        agents_router,
        loader=agent_loader,
        home=settings.provided.home,
        state=agent_store,
        version=version,
        cards=providers.Singleton(RemoteCards, connections=connections, client=providers.Singleton(SdkA2AClient)),
    )
    policies = providers.Singleton(
        policy_report, settings=settings, env=env, loader=agent_loader, connections=connections
    )
    dashboard: Singleton[APIRouter] = providers.Singleton(
        dashboard_router, source=source, viewers=viewers, problems=providers.Singleton(policy_problems, report=policies)
    )
    budgets: Singleton[Budgets] = providers.Singleton(budgets_for, env=env, source=source)
    budgets_routes: Singleton[APIRouter] = providers.Singleton(budgets_router, budgets=budgets, viewers=viewers)
    policies_routes: Singleton[APIRouter] = providers.Singleton(policies_router, report=policies)
    redact: Singleton[Redactor] = providers.Singleton(redactor_for, env=env)
    jobs: Singleton[JobService] = providers.Singleton(
        JobService, source=source, state=job_store, redact=redact
    )
    job_actions = providers.Singleton(partial, JobActions, jobs, people)
    """Called with who asks and the way in, it gives what they may change."""
    trace_hub: Singleton[TraceHub] = providers.Singleton(trace_hub_for, env=env)
    jobs_routes: Singleton[APIRouter] = providers.Singleton(
        jobs_router, jobs=jobs, viewers=viewers, actions=job_actions, hub=trace_hub, desks=desks
    )

    planner: Singleton[PlannerService] = providers.Singleton(
        planner_for, settings=settings, env=env, redact=redact
    )
    findings: Singleton[Findings] = providers.Singleton(
        Findings, store=providers.Singleton(finding_store, env=env), jobs=jobs, actions=job_actions
    )
    scans: Singleton[Scans | None] = providers.Singleton(scans_for, settings=settings, env=env, jobs=jobs)
    tasks: Singleton[Tasks] = providers.Singleton(
        tasks_for, settings=settings, env=env, people=people, redact=redact
    )
    planner_routes: Singleton[APIRouter] = providers.Singleton(
        planner_router, planner=planner, findings=findings, scans=scans, tasks=tasks, viewers=viewers
    )

    reads = providers.Singleton(
        reads_for, source=source, jobs=jobs, desks=desks, connections=connections, policies=policies, findings=findings,
        budgets=budgets,
    )
    mcp = providers.Singleton(
        partial,
        add_mcp,
        jobs=jobs,
        reads=reads,
        actions=job_actions,
        allowed_hosts=settings.provided.allowed_hosts,
        version=version,
        viewer_of=providers.Singleton(viewer_of, auth=auth, viewers=viewers),
        desks=desks,
        user_of=providers.Singleton(token_user_of, auth=auth),
        planner=planner,
    )

    app: Singleton[FastAPI] = providers.Singleton(
        create_app,
        settings=settings,
        public=providers.List(v1, auth_routes),
        routers=providers.List(
            dashboard, trackers_routes, jobs_routes, people_routes, desks_routes, planner_routes, audit_routes
        ),
        shared=providers.List(connections_routes, agents_routes, policies_routes, budgets_routes),
        admin_to_write=providers.Object(require_admin_to_write),
        guard=guard,
        mcp=mcp,
        hub=trace_hub,
    )


def build_app(env: Mapping[str, str]) -> FastAPI:
    """Build the app from an environment mapping (``os.environ`` in production)."""
    app: FastAPI = Container(env=env).app()
    return app
