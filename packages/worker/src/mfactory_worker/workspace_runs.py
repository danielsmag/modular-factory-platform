"""Running an agent that works in a workspace: a copy of the job's repository, in the sandbox.

An agent whose ``agent.yaml`` says ``workspace: read`` looks around and runs commands there; ``write`` also changes
files, and what it changed becomes a commit on the job's branch ``factory/MF-<id>`` and, the first time, a
pull request. The worker's loop calls ``run`` instead of running the agent by itself, and does the rest as for any
agent: it saves the answer, moves the job on the outcome, and keeps the files.

What is made is written on the job as soon as it exists (``JobStore.record``), so a failure after the commit does not
make the commit again: the next try opens the workspace at the branch and goes on from there.
"""

import logging
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Final, Literal, Protocol

from mfactory_agents import AgentResult, AgentRunner
from mfactory_agents.model import AgentSpec
from mfactory_agents.project_guides import ProjectGuides, load_guides
from mfactory_agents.project_hooks import CLAUDE_FILE, CURSOR_FILE, Hook, ProjectHooks, parse_hooks
from mfactory_agents.project_plugins import ProjectPlugins, find_plugins
from mfactory_agents.runner import AgentTool
from mfactory_agents.workspace_tools import workspace_tools
from mfactory_core.errors import FactoryError
from mfactory_core.github import GitHubContents, GitHubError, GitHubPulls, PullRequest
from mfactory_core.jobs import Job, JobStore
from mfactory_core.jobs.comments import inert
from mfactory_core.projects import FOLDER, ProjectLoader, Subscription
from mfactory_worker.sandbox_client import SandboxClient, SandboxError
from mfactory_worker.trace_writer import TraceWriter
from mfactory_worker.workspace import Change, Workspace

log = logging.getLogger("mfactory.worker")

READY: Final[Literal['READY']] = "READY"
"""What a build answers when the change is made and tested."""
BLOCKED: Final[Literal['BLOCKED']] = "BLOCKED"
"""What a build answers when it cannot make the change: nothing is committed. Also what a build that changed no file
is taken to have said."""
MAX_DIFF_CHARS: Final[int] = 60_000
"""The most of a pull request's diff that ``diff.md`` keeps: the review and a later build read it as input."""
MAX_SUMMARY_CHARS: Final[int] = 6_000
TITLE_CHARS: Final[int] = 120


class Subscriptions(Protocol):
    """The projects the home follows."""

    def get(self, project: str) -> Subscription:
        """Raises ProjectNotFoundError."""
        ...


class HomeSubscriptions:
    """The subscriptions in a home's ``projects/``, read again on each ask so an edit applies at once."""

    def __init__(self, home: Path, loader: ProjectLoader) -> None:
        self._home: Path = home
        self._loader: ProjectLoader = loader

    def get(self, project: str) -> Subscription:
        return self._loader.load(self._home / FOLDER, self._home).get(project)


@dataclass(frozen=True, slots=True)
class Executed:
    """What a run in a workspace gave the step."""

    result: AgentResult
    job: Job
    """The job with what the run made on it: the branch, the head commit, the pull request."""
    outcome: str | None
    """The outcome to move the job by: the agent's, or ``BLOCKED`` when it said READY and changed nothing."""
    reason: str = ""
    """What the run made, for the job's history: the commit, the pull request."""
    diff: str | None = None
    """The branch's whole change against its base, as ``diff.md`` keeps it. None when nothing was committed."""


class WorkspaceRuns:
    """Opens workspaces, runs agents in them, and turns a change into a commit and a pull request.

    Takes the sandbox (None when there is no token for it), GitHub, the job store and the home's projects, so a test
    passes a real sandbox on a local port and a fake GitHub.
    """

    def __init__(
        self,
        sandbox: SandboxClient | None,
        github: GitHubContents,
        pulls: GitHubPulls,
        subscriptions: Subscriptions,
        jobs: JobStore,
        *,
        workspace_hours: float = 24.0,
        public_url: str = "",
    ) -> None:
        self._sandbox: SandboxClient | None = sandbox
        self._github: GitHubContents = github
        self._pulls: GitHubPulls = pulls
        self._subscriptions: Subscriptions = subscriptions
        self._jobs: JobStore = jobs
        self._hours: float = workspace_hours
        self._public_url: str = public_url

    def problem(self, job: Job) -> str | None:
        """Why a workspace cannot be opened for this job now, so the step waits, or None."""
        if self._sandbox is None:
            return "the sandbox has no token: set MFACTORY_SANDBOX_TOKEN in .env, and run `docker compose up -d` again"
        try:
            self._subscriptions.get(job.project)
        except FactoryError as e:
            return str(e)
        return None

    @contextmanager
    def opened(
        self, job: Job, ref: str | None, note: Callable[[str], None] | None = None
    ) -> Iterator[Workspace]:
        """A workspace of the job's repository at ``ref`` (None: its default branch), removed at the end of the
        block."""
        assert self._sandbox is not None  # `problem` said so before this was called
        workspace: Workspace = Workspace.open(
            self._sandbox,
            self._github,
            self._subscriptions.get(job.project).repo,
            ref,
            f"job-{job.id}-v{job.version}-{job.step}",
            hours=self._hours,
            note=note,
        )
        try:
            yield workspace
        finally:
            try:
                workspace.close()
            except SandboxError as e:  # the janitor removes it later
                log.warning("job %s: cannot remove its workspace: %s", job.key, e)

    def run(
        self,
        job: Job,
        agent: AgentSpec,
        options: Mapping[str, Any],
        text: str,
        runner: AgentRunner,
        allowed: Sequence[str],
        worker: str,
        trace: TraceWriter | None = None,
        connected: Sequence[AgentTool] = (),
    ) -> Executed:
        """Run ``agent`` in a workspace of ``job``'s repository, and commit what it changed when it is ready.

        ``options`` are the step's keys (``pr``, ``rules``, ``skills``, ``hooks``, ``plugins``), and ``allowed``
        the outcomes the step takes: a change is committed only for an outcome the step would accept. ``trace`` is told
        what the agent does, and what is made. ``connected`` are the tools of the agent's connections: the
        repository's hooks are not run around them.
        Raises what the workspace, GitHub or the agent raise.
        """
        subscription: Subscription = self._subscriptions.get(job.project)
        note: Callable[[str], None] | None = trace.note if trace else None
        # A later build goes on from the branch; None is the default branch.
        with self.opened(job, job.branch or subscription.branch, note) as workspace:
            paths: list[str] = [entry.path for entry in workspace.tree()]
            plugins: ProjectPlugins = _plugins(workspace, paths, options, note)
            guides: str = _guides(workspace, paths, options, plugins, note)
            tools: list[AgentTool] = workspace_tools(workspace, writable=agent.workspace == "write")
            hooks: ProjectHooks | None = _hooks(workspace, paths, options, plugins, note)
            if hooks:
                guides += hooks.session_start()
                tools = hooks.around(tools)
            given: str = text + _rules(options) + guides
            result: AgentResult = runner.run(agent, given, [*tools, *connected], listener=trace)
            if agent.workspace != "write" or result.outcome not in allowed or result.outcome == BLOCKED:
                return Executed(result, job, result.outcome)
            return self._commit(job, subscription, workspace, options, result, worker, trace)

    def _commit(
        self,
        job: Job,
        subscription: Subscription,
        workspace: Workspace,
        options: Mapping[str, Any],
        result: AgentResult,
        worker: str,
        trace: TraceWriter | None,
    ) -> Executed:
        pr: str = str(options.get("pr", "draft"))
        changes: list[Change] = workspace.changes()
        pending: bool = pr != "none" and job.head_sha is not None and job.pr_number is None
        if not changes and not pending:
            reason: str = "the build changed no file" if job.head_sha is None else "the build changed no file this time"
            return Executed(result, job, BLOCKED, reason)
        branch: str = job.branch or f"factory/{job.key}"
        done: list[str] = []
        if changes:
            head: str = workspace.commit(branch, _commit_message(job), changes)
            job = replace(job, branch=branch, head_sha=head)
            self._jobs.record(job.id, worker, branch=branch, head_sha=head)
            done.append(f"committed {head[:7]} to {branch}")
            if trace:
                trace.note(done[-1].capitalize())
        base: str = subscription.branch or self._github.default_branch(subscription.repo)
        if pr != "none" and job.pr_number is None:
            pull: PullRequest = self._pulls.create_pull(
                subscription.repo,
                head=branch,
                base=base,
                title=job.title.strip()[:TITLE_CHARS] or job.key,
                body=_pull_body(job, result.text, self._public_url),
                draft=pr == "draft",
            )
            job = replace(job, pr_number=pull.number, pr_url=pull.url)
            self._jobs.record(job.id, worker, pr_number=pull.number, pr_url=pull.url)
            done.append(f"opened {'draft ' if pr == 'draft' else ''}pull request #{pull.number}")
            if trace:
                trace.note(done[-1].capitalize())
        return Executed(result, job, result.outcome, "; ".join(done), self._diff(subscription.repo, base, job))

    def _diff(self, repo: str, base: str, job: Job) -> str:
        """The whole change of the branch against its base, as a pull request shows it: not only this run's part."""
        assert job.head_sha is not None
        try:
            text: str = self._github.compare_diff(repo, base, job.head_sha)
        except GitHubError as e:
            return f"The diff could not be read from GitHub: {e}"
        if len(text) > MAX_DIFF_CHARS:
            text = f"{text[:MAX_DIFF_CHARS]}\n(the diff is cut here: {len(text) - MAX_DIFF_CHARS} more characters)"
        return f"```diff\n{text}\n```"


def _rules(options: Mapping[str, Any]) -> str:
    """The step's rules files, as a line in the agent's input. ``user:`` files are the person's own: not here."""
    files: list[str] = [name for name in options.get("rules", ()) if not str(name).startswith("user:")]
    if not files:
        return ""
    return (
        "\n## Rules files\n\nThe pipe lists these for this step. "
        f"Read them first, if they are in the repository and not given below: {', '.join(files)}\n"
    )


def _plugins(
    workspace: Workspace, paths: Sequence[str], options: Mapping[str, Any], note: Callable[[str], None] | None
) -> ProjectPlugins:
    """The plugins the repository holds. The step's ``plugins`` names the folders of the ones to use."""
    found: ProjectPlugins = find_plugins(paths, workspace.read, options.get("plugins"))
    if note:
        for problem in found.problems:
            note(problem)
        if found.plugins:
            note(f"Project plugins: {', '.join(f'{p.name} ({p.root})' for p in found.plugins)}")
    return found


def _guides(
    workspace: Workspace,
    paths: Sequence[str],
    options: Mapping[str, Any],
    plugins: ProjectPlugins,
    note: Callable[[str], None] | None,
) -> str:
    """The repository's own skills and rules, for the agent's input. The step's ``skills`` names the ones to offer."""
    guides: ProjectGuides = load_guides(paths, workspace.read, options.get("skills"), plugins)
    if note:
        for problem in guides.problems:
            note(problem)
        if guides.skills or guides.rules:
            named: list[str] = [*(s.name for s in guides.skills), *(r.path for r in guides.rules)]
            note(f"Project skills and rules: {', '.join(named)}")
    return guides.as_text()


def _hooks(
    workspace: Workspace,
    paths: Sequence[str],
    options: Mapping[str, Any],
    plugins: ProjectPlugins,
    note: Callable[[str], None] | None,
) -> ProjectHooks | None:
    """The repository's own hooks and its plugins', or None when it has none or the step says ``hooks: false``."""
    if options.get("hooks") is False:
        return None
    hooks: list[Hook] = []
    read: list[tuple[str, tuple[list[Hook], list[str]]]] = [
        (file, parse_hooks(file, workspace.read(file))) for file in (CLAUDE_FILE, CURSOR_FILE) if file in paths
    ]
    for plugin in plugins.plugins:
        for kept in plugin.hooks:
            parsed = parse_hooks(kept.file, kept.content, cursor=plugin.is_cursor, plugin_root=plugin.root)
            read.append((kept.file, parsed))
    for file, (found, problems) in read:
        hooks += found
        if note:
            for problem in problems:
                note(problem)
            if found:
                note(f"Project hooks: {len(found)} from {file}")
    return ProjectHooks(hooks, workspace.run, workspace.read, workspace.id, note) if hooks else None


def _commit_message(job: Job) -> str:
    title: str = job.title.strip().splitlines()[0][:72] if job.title.strip() else job.key
    ticket: str = f" ({job.issue.key})" if job.issue is not None and job.issue.source == "jira" else ""
    return f"{title}\n\nBuilt by the factory for {job.key}{ticket}.\n"


def _pull_body(job: Job, summary: str, public_url: str) -> str:
    """The pull request's text: what it closes, where the job is, and the agent's own summary, with no live mention."""
    lines: list[str] = []
    if job.issue is not None and job.issue.source == "jira":
        lines += [f"For [{job.issue.key}]({job.issue.url})", ""]  # GitHub cannot close a ticket
    elif job.issue is not None:
        lines += [f"Closes #{job.issue.key}", ""]
    built: str = f"Built by the factory for {job.key}."
    if public_url.startswith(("http://", "https://")):
        link: str = f"{public_url.rstrip('/')}/#/jobs/{job.id}"
        built = f"Built by the factory for [{job.key}]({link})."
    lines += [built, ""]
    kept: list[str] = summary.strip().splitlines()
    if kept and kept[-1].strip().strip("*_`").startswith("OUTCOME:"):
        kept = kept[:-1]  # the outcome is for the platform, not for the reader
    text: str = "" if job.private_text else "\n".join(kept).strip()
    if text:
        cut: str = text[:MAX_SUMMARY_CHARS] + ("\n…" if len(text) > MAX_SUMMARY_CHARS else "")
        lines += ["## What the agent says it did", "", inert(cut)]
    return "\n".join(lines) + "\n"

