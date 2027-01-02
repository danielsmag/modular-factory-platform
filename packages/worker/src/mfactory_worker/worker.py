"""One worker: the loop that runs a job's agent steps.

A job is claimed (a lease the worker renews while it works), its step's deployed agent runs once, and the job is
moved with the engine and saved. The engine decides the next step; the agent only answers. A step the worker cannot
run waits with a note instead of failing: there is no agent of that name, no model key, or an agent that works in a
workspace and no sandbox for it. A failed run is retried after a back-off, and the third failure sends the job to
``escalate_to`` with the error as the reason.

Every tool call of a run is checked against the home's ``policies/`` (ADR 0027), which are read when the run starts. A
policy file that cannot be read parks the step, so a broken file frees no agent.

A step whose project, or the whole organization, has reached its monthly budget waits too (ADR 0045), and goes on once
the budget is raised or a new month begins. An agent already at work ends its step.

An agent that runs elsewhere (``a2a`` in its ``agent.yaml``) is asked through ``RemoteStep`` (``remote_step.py``),
which never holds the worker: the job is given back while the agent works. Its answer is taken as any other's.

An agent with a ``workspace`` runs through ``WorkspaceRuns`` (``workspace_runs.py``): its tools work on a copy of the
job's repository in the sandbox, and what it changes is committed and opened as a pull request. Everything else
here is the same for it.

A ``checks`` step has no agent: ``ChecksStep`` (``checks_step.py``) reads the repository's CI and runs the step's
commands. When neither can tell, the job is given to a person at the same step.

A person who moves the job while the agent runs wins: the worker's save names the version it read, fails, and the
worker drops its result.
"""

import logging
import threading
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

from mfactory_agents import AgentLoader, AgentRunner
from mfactory_agents.mcp_tools import ToolsUnavailableError
from mfactory_agents.model import AgentError, AgentSpec
from mfactory_agents.policies import Decision, PolicyError, PolicySet, RunScope, ToolGuard
from mfactory_agents.runner import AgentResult, AgentTool, RunListener, parse_outcome
from mfactory_agents.snapshot import running_agent
from mfactory_agents.store import AgentStore
from mfactory_connections import ConnectionsError, ConnectionsState, ModelKeys, needs_key
from mfactory_core.budgets import Budgets
from mfactory_core.errors import FactoryError
from mfactory_core.jobs import (
    JOBS_STEP,
    MAX_TEXT_CHARS,
    WORKER_STEP_TYPES,
    Job,
    JobConflictError,
    JobError,
    JobFile,
    JobStore,
    Run,
    RunStatus,
    TraceStore,
    clip,
    escalate,
    hand_over,
    input_text,
    move,
    outcomes,
)
from mfactory_core.jobs.model import RETRY_NOTE, job_key
from mfactory_core.jobs.picks import chosen_by, offer, read_pick
from mfactory_core.jobs.proposals import Directory, ProposalError, approval_of, ask, check, read
from mfactory_core.pipes.model import PipeError, Pipeline, Step
from mfactory_core.pipes.resolve import pipeline_from_declaration
from mfactory_core.pricing import PriceBook
from mfactory_core.redact import Redactor, env_secrets
from mfactory_core.users import holder_team
from mfactory_worker.agent_connections import AgentConnections, Connected
from mfactory_worker.checks_step import CannotCheckError, ChecksStep, CiRunning, Ended, ForPerson
from mfactory_worker.jobs_step import CannotOpenError, JobsStep
from mfactory_worker.otel import OtelExport
from mfactory_worker.remote_step import (
    Answered,
    CannotAskError,
    CannotSendError,
    RemoteFailedError,
    RemoteStep,
    Waiting,
    Work,
)
from mfactory_worker.trace_writer import RunExport, TraceWriter
from mfactory_worker.workspace_runs import Executed, WorkspaceRuns

log = logging.getLogger("mfactory.worker")

REVIEWER: Final = "reviewer"
"""The agent a ``review`` step runs. An ``agent`` step runs the agent named after the step."""
STEP_TYPES: Final[tuple[str, ...]] = tuple(sorted(WORKER_STEP_TYPES))


def agent_name_for(step_name: str, step_type: str) -> str:
    return REVIEWER if step_type == "review" else step_name


@dataclass(frozen=True, slots=True)
class WorkerSettings:
    lease_seconds: float = 120.0
    """How long a claim lasts without being renewed. A worker that died leaves its job after this long."""
    poll_seconds: float = 2.0
    """The wait when no job is due."""
    max_attempts: int = 3
    """A step that fails this many times goes to ``escalate_to``."""
    retry_seconds: float = 30.0
    """The wait after a first failure; it doubles with each attempt."""
    park_seconds: float = 300.0
    """The wait before a step that cannot run is looked at again, so a later deploy is picked up."""
    drop_seconds: float = 60.0
    """How often an idle worker looks for the tasks of remote agents that nobody waits for."""


class _CannotCheckError(FactoryError):
    """The policies, or what they need to know of the job, cannot be read: the agent must not run."""


@dataclass(frozen=True, slots=True)
class _Checks:
    policies: PolicySet
    scope: RunScope


class _Lease:
    """Keeps a claim alive on a thread while an agent runs, as a ``with`` block."""

    def __init__(self, jobs: JobStore, job_id: int, worker: str, settings: WorkerSettings) -> None:
        self._jobs, self._job_id, self._worker, self._settings = jobs, job_id, worker, settings
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._renew, daemon=True)

    def __enter__(self) -> None:
        self._thread.start()

    def __exit__(self, *exc: object) -> None:
        self._done.set()
        self._thread.join()

    def _renew(self) -> None:
        while not self._done.wait(self._settings.lease_seconds / 3):
            try:
                self._jobs.renew(self._job_id, self._worker, self._settings.lease_seconds)
            except JobError as e:  # the next renewal tries again; the save checks the version anyway
                log.warning("job %s: cannot renew the claim: %s", job_key(self._job_id), e)


class _Guarded:
    """A runner whose tool calls are all asked of ``guard``."""

    def __init__(self, runner: AgentRunner, guard: ToolGuard) -> None:
        self._runner = runner
        self._guard = guard

    def run(
        self,
        agent: AgentSpec,
        text: str,
        tools: Sequence[AgentTool] = (),
        listener: RunListener | None = None,
        guard: ToolGuard | None = None,
    ) -> AgentResult:
        return self._runner.run(agent, text, tools, listener=listener, guard=self._guard)


class Worker:
    """Takes its collaborators, so a test passes fakes: the stores, the loader of default agents, a runner.

    ``keys`` finds each model's API key (connections, then ``env``); without it only ``env`` is read. ``workspaces``
    runs the agents that work on the job's repository; without it a step with such an agent waits. ``traces`` keeps
    what each agent does (see ``trace_writer.py``); without it nothing is kept. ``prices`` works out the cost of a run's
    tokens (the built-in ones when not given). ``export`` is the optional OTLP copy of each run's trace (``otel.py``).
    ``jobs_step`` does the steps that open sub jobs; without it such a step waits.
    ``checks_step`` does the steps that check the job's commit; without it such a step waits.
    ``connections`` opens the systems an agent's ``connections`` name; without it a step with such an agent waits.
    ``directory`` is whom an agent may propose sub jobs to; without it none is asked to. ``policies`` reads the home's
    policies for a run, and ``project_team`` is the team that owns a project; without them nothing is checked.
    ``remote_step`` asks the agents that run elsewhere; without it a step with such an agent waits.
    ``budgets`` says when a project may start no more runs this month; without it nothing is capped.
    """

    def __init__(
        self,
        name: str,
        jobs: JobStore,
        deployments: AgentStore,
        loader: AgentLoader,
        runner: AgentRunner,
        env: Mapping[str, str],
        snapshots: Path,
        settings: WorkerSettings | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        keys: ModelKeys | None = None,
        project_key: Callable[[str, str], str | None] | None = None,
        workspaces: WorkspaceRuns | None = None,
        traces: TraceStore | None = None,
        prices: PriceBook | None = None,
        export: OtelExport | None = None,
        jobs_step: JobsStep | None = None,
        directory: Callable[[], Directory] | None = None,
        connections: AgentConnections | None = None,
        policies: Callable[[], PolicySet | None] | None = None,
        project_team: Callable[[str], str] | None = None,
        remote_step: RemoteStep | None = None,
        budgets: Budgets | None = None,
        checks_step: ChecksStep | None = None,
    ) -> None:
        self._name = name
        self._jobs = jobs
        self._deployments = deployments
        self._loader = loader
        self._runner = runner
        self._env = env
        self._keys: ModelKeys = keys or ModelKeys(ConnectionsState(None), env)
        self._project_key = project_key
        self._workspaces = workspaces
        self._traces = traces
        self._prices = prices
        self._export = export
        self._jobs_step = jobs_step
        self._directory = directory
        self._connections = connections
        self._policies = policies
        self._project_team = project_team
        self._remote_step = remote_step
        self._budgets = budgets
        self._checks_step = checks_step
        self._snapshots = snapshots
        self._settings: WorkerSettings = settings or WorkerSettings()
        self._clock = clock
        self._drop_after: datetime = clock()

    def run_forever(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                worked: bool = self.run_one()
            except JobError as e:  # the database is down or not ready: wait, and ask again
                log.error("cannot reach the job store: %s", e)
                worked = False
            if not worked:
                stop.wait(self._settings.poll_seconds)

    def run_one(self) -> bool:
        """Claim one job and do its step. False when no job was due."""
        job: Job | None = self._jobs.claim(self._name, STEP_TYPES, self._settings.lease_seconds)
        if job is None:
            self._drop_left()
            return False
        try:
            self._step(job)
        except JobConflictError:
            log.info("job %s: moved by someone else meanwhile, so the result is dropped", job.key)
        except PipeError as e:  # the job's own copy of its pipe is damaged: say so, and leave it to a person
            self._park(job, f"the job's pipe cannot be rebuilt: {e}")
        return True

    def _drop_left(self) -> None:
        """With nothing to do, now and then: end what remote agents still do for steps their jobs have left."""
        if self._remote_step is None or self._clock() < self._drop_after:
            return
        self._drop_after = self._clock() + timedelta(seconds=self._settings.drop_seconds)
        self._remote_step.drop_left(self._jobs)

    def _step(self, job: Job) -> None:
        pipeline = pipeline_from_declaration(job.pipe, job.pipe_declaration, f"job {job.id}")
        if job.attempts > self._settings.max_attempts:  # claimed again after a worker died mid-run
            self._jobs.save(escalate(job, pipeline, f"a worker failed {job.attempts - 1} times on this step"))
            return
        if job.step_type == JOBS_STEP:
            return self._sub_jobs(job, pipeline)
        if job.step_type == "checks":
            return self._check_commit(job, pipeline)
        agent_name: str = agent_name_for(job.step, job.step_type)
        try:
            agent: AgentSpec | None = self._find(agent_name)
        except AgentError as e:  # a try with no model: its run says why it failed
            trace = self._open_trace(job, agent_name, None)
            return self._fail(job, f"the deployed {agent_name} agent cannot be loaded: {e}", trace)
        if agent is None:
            return self._park(job, f'no agent "{agent_name}": deploy one with that name, or report the outcome by hand')
        if agent.a2a is not None:
            return self._remote(job, agent, pipeline)
        problem: str | None = self._key_problem(job, agent) or self._workspace_problem(job, agent)
        if problem:
            return self._park(job, f"{agent_name} {problem}")
        spent: str = self._budgets.problem(job.project) if self._budgets else ""
        if spent:
            return self._park(job, spent)

        try:
            checks: _Checks | None = self._checks(job, agent_name)
        except _CannotCheckError as e:
            return self._park(job, f"{agent_name} cannot run: {e}")

        parent: Job | None = None if job.parent_id is None else self._jobs.get(job.parent_id)
        others: Directory | None = self._others(job, pipeline)
        task: str = ask(others) if others is not None else offer(pipeline, job.step)
        reads: list[str] | None = pipeline.steps[job.step].options.get("reads")
        text: str = input_text(job, self._jobs.files(job.id), parent, task, reads)
        allowed: list[str] = outcomes(job, pipeline)
        trace: TraceWriter | None = None
        try:
            with _Lease(self._jobs, job.id, self._name, self._settings), self._connected(job, agent) as connected:
                if agent.connections and self._connections is not None:
                    job = self._connections.mark(job, parent)
                trace = self._open_trace(job, agent_name, agent, connected.secrets)
                if reads is not None and trace is not None:  # what the agent saw is not all the job has
                    trace.note(f"Given: {', '.join(reads) or 'nothing from the job'}")
                runner: AgentRunner = self._runner
                if checks is not None:
                    runner = _Guarded(runner, self._guard(checks, trace))
                executed: Executed = self._execute(job, agent, pipeline, text, allowed, trace, connected.tools, runner)
        except ToolsUnavailableError as e:
            return self._park(job, f"{agent_name} {e}")
        except Exception as e:  # a model, a tool or the network can raise anything: this step failed, not the worker
            return self._fail(job, f"{agent_name} failed: {type(e).__name__}: {e}", trace)
        self._take_answer(job, agent, pipeline, executed, allowed, others, trace)

    def _take_answer(
        self,
        job: Job,
        agent: AgentSpec,
        pipeline: Pipeline,
        executed: Executed,
        allowed: list[str],
        others: Directory | None,
        trace: TraceWriter | None,
    ) -> None:
        """Move the job by the agent's answer, when it is one the step takes."""
        agent_name: str = agent.name
        if executed.outcome is None:
            return self._fail(job, f"{agent_name} did not end with OUTCOME: <{' | '.join(agent.outcomes)}>", trace)
        if executed.outcome not in allowed:
            return self._fail(job, f'step "{job.step}" takes {", ".join(allowed)}, not {executed.outcome}', trace)
        picks_for: Step | None = chosen_by(pipeline, job.step)
        if picks_for is not None and read_pick(executed.result.text, picks_for) is None:
            return self._fail(job, f"{agent_name} did not name sub jobs of the list on an `OPEN:` line", trace)
        if others is not None:
            try:
                check(read(executed.result.text), others)
            except ProposalError as e:
                return self._fail(job, f"{agent_name} proposed sub jobs that cannot be opened: {e}", trace)
        now: datetime = self._clock()
        moved: Job = move(
            executed.job,
            pipeline,
            executed.outcome,
            reason=executed.reason,
            by=f"agent:{agent_name}",
            usage=executed.result.usage,
            at=now,
        )
        written: list[JobFile] = [JobFile(f"{job.step}.md", job.step, executed.result.text, now)]
        if executed.diff is not None:
            written.append(JobFile("diff.md", job.step, executed.diff, now))
        try:
            self._jobs.save(moved, written)
        except JobConflictError:
            self._end_trace(trace, "dropped", outcome=executed.outcome)
            raise
        except Exception as e:
            self._end_trace(trace, "failed", error=f"the result could not be saved: {e}")
            raise
        self._end_trace(trace, "succeeded", outcome=executed.outcome)
        log.info("job %s: %s -> %s (%s)", job.key, job.step, moved.step, executed.outcome)

    def _remote(self, job: Job, agent: AgentSpec, pipeline: Pipeline) -> None:
        """The step of an agent that runs elsewhere: send it the work, or ask how it goes (``remote_step.py``)."""
        if self._remote_step is None:
            return self._park(job, f"{agent.name} is a remote agent, and this worker cannot call one")
        try:
            checks: _Checks | None = self._checks(job, agent.name)
        except _CannotCheckError as e:
            return self._park(job, f"{agent.name} cannot run: {e}")
        parent: Job | None = None if job.parent_id is None else self._jobs.get(job.parent_id)
        reads: list[str] | None = pipeline.steps[job.step].options.get("reads")
        work = Work(
            # Never the directory of projects and teams: nothing in the pipe says to send that out.
            given=input_text(job, self._jobs.files(job.id), parent, offer(pipeline, job.step), reads),
            reads=reads,
            parent=parent,
            worker=self._name,
            allows=lambda tool: None if checks is None else checks.policies.decide(checks.scope, tool, writing=True),
            redactor=lambda secrets: self._redactor(job, None, secrets),
            writer=lambda run, redactor: self._writer(job, run, redactor),
        )
        try:
            with _Lease(self._jobs, job.id, self._name, self._settings):
                found: Waiting | Answered = self._remote_step.take(job, agent, work)
        except CannotSendError as e:
            return self._park(job, f"{agent.name} {e}")
        except RemoteFailedError as e:
            return self._fail(job, f"{agent.name} failed: {e}", e.trace)
        except CannotAskError as e:
            error: str = f"{agent.name} could not be asked how it goes: {e}"
            if job.attempts >= self._settings.max_attempts:
                return self._fail(job, error, e.trace)
            e.trace.note(error)
            return self._fail(job, error)  # its run stays open: the task may still end well
        except JobError:  # the database: its error is the loop's to report
            raise
        except Exception as e:  # a store or an answer nobody foresaw: this step failed, not the worker
            return self._fail(job, f"{agent.name} failed: {type(e).__name__}: {e}")
        if isinstance(found, Waiting):
            return self._release(job, found.note, found.seconds, attempts=found.attempts)
        outcome: str | None = parse_outcome(found.text, agent.outcomes)
        result = AgentResult(clip(found.text, MAX_TEXT_CHARS), outcome)
        executed = Executed(result, found.job, outcome)
        self._take_answer(found.job, agent, pipeline, executed, outcomes(job, pipeline), None, found.trace)

    def _others(self, job: Job, pipeline: Pipeline) -> Directory | None:
        """Whom the agent at the job's step may propose sub jobs to. None when it is not one that may."""
        if self._directory is None or job.parent_id is not None or approval_of(pipeline, job.step) is None:
            return None
        try:
            return self._directory().without(job.project)
        except FactoryError as e:  # the step does not need it: the agent proposes nothing this time
            log.warning("job %s: cannot read the projects and teams, so no sub jobs are proposed: %s", job.key, e)
            return None

    def _sub_jobs(self, job: Job, pipeline: Pipeline) -> None:
        if self._jobs_step is None:
            return self._park(job, "this worker cannot open sub jobs")
        try:
            done: str = self._jobs_step.run(job, pipeline, self._jobs, self._name, self._clock())
        except CannotOpenError as e:
            return self._park(job, str(e))
        log.info("job %s: %s: %s", job.key, job.step, done)

    def _check_commit(self, job: Job, pipeline: Pipeline) -> None:
        if self._checks_step is None:
            return self._park(job, "this worker cannot check a commit")
        try:
            with _Lease(self._jobs, job.id, self._name, self._settings):
                found: Ended | CiRunning | ForPerson = self._checks_step.run(
                    job, pipeline.steps[job.step], self._clock()
                )
        except CannotCheckError as e:
            return self._park(job, str(e))
        except Exception as e:  # GitHub, the sandbox or the network: this step failed, not the worker
            return self._fail(job, f"{job.step} could not run: {type(e).__name__}: {e}")
        if isinstance(found, CiRunning):
            # A look that worked starts the count again, or errors hours apart would add up to an escalation.
            return self._release(job, found.note, found.seconds, attempts=0)
        if isinstance(found, ForPerson):
            self._jobs.save(hand_over(job, found.why))
            log.info("job %s: %s is given to a person: %s", job.key, job.step, found.why)
            return
        allowed: list[str] = outcomes(job, pipeline)
        if found.outcome not in allowed:
            return self._fail(job, f'step "{job.step}" takes {", ".join(allowed)}, not {found.outcome}')
        now: datetime = self._clock()
        moved: Job = move(job, pipeline, found.outcome, reason=found.reason, at=now)
        self._jobs.save(moved, [JobFile(f"{job.step}.md", job.step, found.text, now)])
        log.info("job %s: %s -> %s (%s)", job.key, job.step, moved.step, found.outcome)

    def _connected(self, job: Job, agent: AgentSpec) -> AbstractContextManager[Connected]:
        """What the agent's connections give one run on ``job``."""
        if not agent.connections:
            return nullcontext(Connected())
        if self._connections is None:
            raise ToolsUnavailableError("uses connections, and this worker has none")
        return self._connections.open(job, agent)

    def _execute(
        self,
        job: Job,
        agent: AgentSpec,
        pipeline: Pipeline,
        text: str,
        allowed: list[str],
        trace: TraceWriter | None,
        tools: Sequence[AgentTool],
        runner: AgentRunner,
    ) -> Executed:
        """Run the agent: in a workspace of the job's repository when it has one, else on the text alone."""
        # The runner finds the model's key from the agent alone, so the project's connection goes in as its `key`.
        effort: str | None = None if job.effort == "default" else job.effort
        agent = replace(agent, key=agent.key or self._project_key_for(job, agent), effort=effort)
        if agent.workspace == "none":
            result = runner.run(agent, text, tools, listener=trace)
            return Executed(result, job, result.outcome)
        assert self._workspaces is not None  # `_workspace_problem` parked the step otherwise
        options = pipeline.steps[job.step].options
        return self._workspaces.run(job, agent, options, text, runner, allowed, self._name, trace, tools)

    def _checks(self, job: Job, agent_name: str) -> _Checks | None:
        """The policies a run is checked against, None when the home has none. Raises _CannotCheckError."""
        try:
            policies: PolicySet | None = self._policies() if self._policies else None
            return None if policies is None else _Checks(policies, self._scope(job, agent_name))
        except PolicyError as e:
            raise _CannotCheckError(str(e)) from e
        except FactoryError as e:  # a team's policy must not be skipped because the team is not known
            raise _CannotCheckError(f"the policies need the project's team: {e}") from e

    def _scope(self, job: Job, agent_name: str) -> RunScope:
        """What the run is part of, for the policies. Raises FactoryError when the project's team cannot be read."""
        owner: str = self._project_team(job.project) if self._project_team else ""
        teams: frozenset[str] = frozenset(t for t in (holder_team(job.assignee), owner) if t)
        return RunScope(agent_name, job.project, job.pipe, teams)

    @staticmethod
    def _guard(checks: _Checks, trace: TraceWriter | None) -> ToolGuard:
        """Asks the policies about each call, and notes in the trace what they refused or would have."""

        def guard(tool: str, writing: bool) -> Decision:
            decision: Decision = checks.policies.decide(checks.scope, tool, writing=writing)
            if decision.message and trace is not None:
                trace.note(f"{tool} {decision.message}")
            return decision

        return guard

    def _open_trace(
        self, job: Job, agent_name: str, agent: AgentSpec | None, secrets: Sequence[str] = ()
    ) -> TraceWriter | None:
        """Begin the run's trace, or None when none is kept. The job's version tells a second visit from a retry."""
        if self._traces is None:
            return None
        try:
            run: Run = self._traces.start_run(
                job.id,
                step=job.step,
                visit=job.version,
                attempt=job.attempts,
                agent=agent_name,
                model=agent.model if agent else "",
                worker=self._name,
            )
        except JobError as e:  # the trace is not the job: run the step without it
            log.warning("job %s: cannot start a trace: %s", job.key, e)
            return None
        return self._writer(job, run, self._redactor(job, agent, secrets))

    def _writer(self, job: Job, run: Run, redactor: Redactor) -> TraceWriter:
        assert self._traces is not None  # the run is in it
        listener: RunExport | None = None
        if self._export is not None:
            try:
                listener = self._export.listener(run, redactor)
            except Exception as e:  # noqa: BLE001 - the export is a copy: the run goes on without it
                log.warning("job %s: cannot start the OTLP export of this run: %s", job.key, e)
        return TraceWriter(self._traces, run, prices=self._prices, redactor=redactor, export=listener)

    def _redactor(self, job: Job, agent: AgentSpec | None, connected: Sequence[str] = ()) -> Redactor:
        """What the trace must not keep: the worker's keys and tokens, the key this agent's model uses, and
        ``connected``, the secrets of its connections.

        ``agent`` is None for a try whose agent could not be loaded, and for a remote one: it has no model, so no key of
        its own.
        """
        secrets: list[str] = [*env_secrets(self._env), *connected]
        try:
            found = self._keys.find(agent.provider, agent.key, self._project_key_for(job, agent)) if agent else None
        except ConnectionsError:  # the step is parked or failed for it elsewhere
            found = None
        if found is not None:
            secrets.append(found.api_key)
        return Redactor(secrets)  # a GitHub token from a connection has the shape of one, which the redactor knows

    @staticmethod
    def _end_trace(
        trace: TraceWriter | None, status: RunStatus, *, outcome: str | None = None, error: str = ""
    ) -> None:
        if trace is not None:
            trace.finish(status, outcome=outcome, error=error)

    def _project_key_for(self, job: Job, agent: AgentSpec) -> str | None:
        """The connection the job's project names for the agent's provider, or None."""
        return self._project_key(job.project, agent.provider) if self._project_key else None

    def _key_problem(self, job: Job, agent: AgentSpec) -> str | None:
        """Why the agent's model has no key, with what to do about it, or None."""
        try:
            found = self._keys.find(agent.provider, agent.key, self._project_key_for(job, agent))
        except ConnectionsError as e:
            return f"cannot get its model key: {e}"
        if found is None and needs_key(agent.provider):
            return f"needs a key for {agent.provider}: {self._keys.advice(agent.provider)}"
        return None

    def _workspace_problem(self, job: Job, agent: AgentSpec) -> str | None:
        if agent.workspace == "none":
            return None
        if self._workspaces is None:
            return "works on the project's files, and this worker has no sandbox for it"
        problem: str | None = self._workspaces.problem(job)
        return f"cannot work on the project's files: {problem}" if problem else None

    def _find(self, name: str) -> AgentSpec | None:
        return running_agent(name, self._deployments, self._loader, self._snapshots)

    def _park(self, job: Job, note: str) -> None:
        """The step cannot run yet. Wait with the reason shown, and do not count it as an attempt."""
        log.info("job %s: %s", job.key, note)
        self._release(job, note, self._settings.park_seconds, attempts=job.attempts - 1)

    def _fail(self, job: Job, error: str, trace: TraceWriter | None = None) -> None:
        log.warning("job %s: %s (attempt %s)", job.key, error, job.attempts)
        self._end_trace(trace, "failed", error=error)
        if job.attempts >= self._settings.max_attempts:
            pipeline = pipeline_from_declaration(job.pipe, job.pipe_declaration, f"job {job.id}")
            self._jobs.save(escalate(job, pipeline, f"{error}; failed {job.attempts} times"))
            return
        wait: float = self._settings.retry_seconds * 2 ** (job.attempts - 1)
        self._release(job, f"{error}{RETRY_NOTE}", wait, attempts=job.attempts)

    def _release(self, job: Job, note: str, wait_seconds: float, *, attempts: int) -> None:
        self._jobs.release(
            job.id, self._name, note=note, run_after=self._clock() + timedelta(seconds=wait_seconds), attempts=attempts
        )
