"""A step done by a remote agent: one the platform does not run, asked over A2A (ADR 0030).

The worker never waits inside a call. The first claim of the step sends the work, keeps the id of the agent's task on
the run, and gives the job back. Each later claim asks about that task once, until it has ended. So a remote agent that
thinks for an hour holds no worker, and a worker that dies, or a network that fails, asks about the same task again.

Nothing here moves the job. ``RemoteStep.take`` says what to do with it: ``Waiting``, ``Answered``, or one of three
errors for a step that cannot start, a run that is over, and an agent that could not be asked this time.
"""

import logging
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

from mfactory.sdk import Connection
from mfactory_agents import AgentSpec, TextDelta, TextDone
from mfactory_agents.mcp_tools import FindConnection
from mfactory_agents.policies import Decision
from mfactory_agents.runner import remote_tool
from mfactory_connections.a2a import A2AClient, RemoteAddress, RemoteAgent, RemoteAgentError, RemoteTask
from mfactory_connections.remote_address import remote_address
from mfactory_core.errors import FactoryError
from mfactory_core.jobs import REMOTE_MODEL, Job, JobError, JobStore, Run, RunClosedError, TraceStore
from mfactory_core.jobs.model import REMOTE_NOTE
from mfactory_core.redact import Redactor
from mfactory_worker.trace_writer import TraceWriter
from mfactory_worker.workspace_runs import Subscriptions

log = logging.getLogger("mfactory.worker")

DEFAULT_TIMEOUT_MINUTES: Final = 60
FIRST_WAIT_SECONDS: Final = 5.0
LONGEST_WAIT_SECONDS: Final = 60.0
LEFT_SECONDS: Final = 60.0
"""How long after a job's move its task counts as left: the worker that made the move ends the run just after it."""


class CannotSendError(FactoryError):
    """Nothing was sent: the job waits with this as its note, and it is no attempt."""


class RemoteFailedError(FactoryError):
    """The run is over without an answer: the next try sends the work again."""

    def __init__(self, message: str, trace: TraceWriter) -> None:
        super().__init__(message)
        self.trace = trace


class CannotAskError(FactoryError):
    """The agent could not be asked about its task. The task may go on, so the next try asks about the same one."""

    def __init__(self, message: str, trace: TraceWriter) -> None:
        super().__init__(message)
        self.trace = trace


@dataclass(frozen=True, slots=True)
class Work:
    """What the worker gives the step for one claim."""

    given: str
    """The step's input: what its ``reads`` names."""
    reads: Sequence[str] | None
    parent: Job | None
    worker: str
    allows: Callable[[str], Decision | None]
    """What the policies say about one call that writes. None: there are none."""
    redactor: Callable[[Sequence[str]], Redactor]
    """Masks the worker's secrets and the ones given."""
    writer: Callable[[Run, Redactor], TraceWriter]


@dataclass(frozen=True, slots=True)
class Waiting:
    """The agent is still working: look again after ``seconds``."""

    note: str
    seconds: float
    attempts: int
    """What the job keeps: an agent that answers has not failed, so earlier failures to ask it are forgotten."""


@dataclass(frozen=True, slots=True)
class Answered:
    text: str
    job: Job
    trace: TraceWriter


class RemoteStep:
    """``find`` looks a connection up by id. ``mark`` keeps a public job's text off GitHub (``AgentConnections.mark``).
    """

    def __init__(
        self,
        client: A2AClient,
        find: FindConnection,
        subscriptions: Subscriptions,
        traces: TraceStore,
        mark: Callable[[Job, Job | None], Job],
        clock: Callable[[], datetime],
    ) -> None:
        self._client = client
        self._find = find
        self._subscriptions = subscriptions
        self._traces = traces
        self._mark = mark
        self._clock = clock

    def take(self, job: Job, agent: AgentSpec, work: Work) -> Waiting | Answered:
        """Send the step's work, or ask about the task it was sent as. Raises CannotSendError, RemoteFailedError and
        CannotAskError."""
        run: Run | None = next(
            (
                r
                for r in self._traces.runs(job.id)
                if r.status == "running" and r.visit == job.version and r.remote_task and r.agent == agent.name
            ),
            None,
        )
        return self._send(job, agent, work) if run is None else self._ask(job, agent, work, run)

    def _send(self, job: Job, agent: AgentSpec, work: Work) -> Waiting | Answered:
        assert agent.a2a is not None  # what makes it remote
        if work.reads is None:
            raise CannotSendError("is sent only what the step's `reads` names: add it to the pipe")
        try:
            remote: RemoteAgent = self._reach(agent.a2a)
            repo: str = self._subscriptions.get(job.project).repo
        except FactoryError as e:
            raise CannotSendError(f"cannot be asked: {e}") from e
        decision: Decision | None = work.allows(remote_tool(agent.a2a))
        if decision is not None and not decision.allowed:
            raise CannotSendError(f"cannot be asked: {decision.tool} {decision.message}")

        job = self._mark(job, work.parent)
        redactor: Redactor = work.redactor(remote.address.secrets)
        text: str = redactor(_message(job, agent, repo, work.given))
        run: Run = self._traces.start_run(
            job.id,
            step=job.step,
            visit=job.version,
            attempt=job.attempts,
            agent=agent.name,
            model=f"{REMOTE_MODEL}{remote.label}",
            worker=work.worker,
        )
        remote = remote.in_session(_session(run))
        trace: TraceWriter = work.writer(run, redactor)
        if decision is not None and decision.message:
            trace.note(f"{decision.tool} {decision.message}")
        try:
            task: RemoteTask = self._client.send(remote, text)
        except RemoteAgentError as e:
            raise RemoteFailedError(str(e), trace) from e
        if task.id:
            try:
                self._traces.set_remote_task(run.id, agent.a2a, task.id)
            except JobError:  # nobody would ask about it again
                self._cancel(remote, task.id)
                raise
        names: str = ", ".join(work.reads) or "nothing from the job"
        trace.note(f"Sent to {remote.label}: {names} ({len(text):,} characters)")
        return self._after(job, agent, run, remote, task, trace, redactor)

    def _ask(self, job: Job, agent: AgentSpec, work: Work, run: Run) -> Waiting | Answered:
        assert run.remote_task and run.remote_connection  # set together
        try:
            remote: RemoteAgent = self._reach(run.remote_connection, run)
            task: RemoteTask = self._client.get(remote, run.remote_task)
        except FactoryError as e:
            raise CannotAskError(str(e), work.writer(run, work.redactor(()))) from e
        redactor: Redactor = work.redactor(remote.address.secrets)
        return self._after(job, agent, run, remote, task, work.writer(run, redactor), redactor)

    def _after(
        self,
        job: Job,
        agent: AgentSpec,
        run: Run,
        remote: RemoteAgent,
        task: RemoteTask,
        trace: TraceWriter,
        redactor: Redactor,
    ) -> Waiting | Answered:
        """What the task's state means for the step."""
        said: str = redactor(task.text)
        if task.state == "completed":
            trace(TextDelta(0, said))
            trace(TextDone(0))
            if task.left_out:
                trace.note(f"Not kept, as only text is: {', '.join(task.left_out)}")
            return Answered(said, job, trace)
        state: str = f"{task.word}: {said}" if said else task.word
        self._note_once(run, trace, f"{remote.label}: {state}")
        if task.state == "failed":
            raise RemoteFailedError(state, trace)
        if task.state == "stopped":
            self._cancel(remote, task.id)
            raise RemoteFailedError(f"it asks for something, and a step has no one to answer: {state}", trace)
        waited: timedelta = self._clock() - run.started_at
        limit: int = agent.timeout_minutes or DEFAULT_TIMEOUT_MINUTES
        if waited >= timedelta(minutes=limit):
            self._cancel(remote, task.id)
            raise RemoteFailedError(f"no answer in {limit} minutes", trace)
        # To wait as long as it has already taken is to double each wait, with nothing to remember.
        seconds: float = min(max(waited.total_seconds(), FIRST_WAIT_SECONDS), LONGEST_WAIT_SECONDS)
        return Waiting(f"{REMOTE_NOTE}{agent.name}: {task.word}", seconds, run.attempt - 1)

    def _note_once(self, run: Run, trace: TraceWriter, text: str) -> None:
        """Note a state the task is in, unless the run's last note says the same: it is asked about many times."""
        try:
            notes: list[object] = [e.data.get("text") for e in self._traces.events(run.id) if e.kind == "note"]
        except JobError as e:  # the trace is not the job
            log.warning("run %s: cannot read its trace: %s", run.id, e)
            return
        if not notes or notes[-1] != text:
            trace.note(text)

    def drop_left(self, jobs: JobStore) -> None:
        """Cancel the tasks nobody will ask about again, and end their runs as ``dropped``: a person moved the job, or
        its step went to another agent."""
        for run in self._traces.remote_runs():
            if not self._is_left(run, jobs.get(run.job_id)):
                continue
            assert run.remote_task and run.remote_connection  # what makes it a remote run
            end: str = "Its task was cancelled."
            try:
                self._client.cancel(self._reach(run.remote_connection, run), run.remote_task)
            except RemoteAgentError as e:  # it may have ended by itself; either way nobody waits for it
                end = f"Its task could not be cancelled: {e}"
            try:
                self._traces.append(run.id, "note", {"text": f"The job went on without it. {end}"})
                self._traces.finish_run(run.id, "dropped")
            except RunClosedError:
                log.info("run %s: another worker ended it first", run.id)

    def _is_left(self, run: Run, job: Job | None) -> bool:
        if job is None:
            return True
        if job.open and job.version == run.visit:
            return any(other.id > run.id for other in self._traces.runs(run.job_id))
        moved: datetime | None = job.history[-1].at if job.history else None
        return moved is None or self._clock() - moved >= timedelta(seconds=LEFT_SECONDS)

    def _reach(self, conn_id: str, run: Run | None = None) -> RemoteAgent:
        """The agent behind a connection, its card read now, in ``run``'s session. Raises RemoteAgentError."""
        try:
            found: Connection = self._find(conn_id)
            address: RemoteAddress = remote_address(conn_id, found.conn_type, found.values)
        except RemoteAgentError:
            raise
        except Exception as e:  # a store can raise its own errors, and none of them may end the worker
            raise RemoteAgentError(f'cannot use the connection "{conn_id}": {e}') from e
        return self._client.card(address if run is None else address.in_session(_session(run)))

    def _cancel(self, remote: RemoteAgent, task_id: str) -> None:
        """Tell the agent to stop. It may refuse, or have ended the task meanwhile."""
        try:
            self._client.cancel(remote, task_id)
        except RemoteAgentError as e:
            log.info("cannot cancel the task %s: %s", task_id, e)


def _session(run: Run) -> str:
    """The session of a run on a host that has them. Made from the run, so any worker can make it again."""
    return str(uuid.uuid5(uuid.NAMESPACE_OID, f"{run.id} {run.started_at.astimezone(UTC).isoformat()}"))


def _message(job: Job, agent: AgentSpec, repo: str, given: str) -> str:
    """What the agent is sent: who asks, what the step reads, and how to end the answer."""
    where: str = f"The repository is {repo}"
    if job.branch:
        where += f", the branch {job.branch}"
    if job.pr_url:
        where += f", the pull request {job.pr_url}"
    ending: str = " or ".join(f"OUTCOME: {word}" for word in agent.outcomes)
    return (
        f"This is the {job.step} step of job {job.key}, in the project {job.project}.\n{where}.\n\n"
        f"{given.strip()}\n\nEnd your answer with one line: {ending}.\n"
    )
