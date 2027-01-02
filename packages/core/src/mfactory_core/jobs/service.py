"""What every way in does with jobs: create one, read one, report a step's outcome, stop one.

It joins the dashboard source (which gives a new job its pipe), the job store, and the engine, so a route and a tool
cannot drift apart. It raises the jobs package's errors and the dashboard's; the caller turns them into a status code
or a tool error. It does not know who asks: what a person changes goes through ``JobActions`` (``actions.py``). The
``dict`` shapes are what ``/api/v1/jobs`` answers and what the MCP tools return.
"""

from collections.abc import Collection, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from mfactory_core.dashboard import DashboardSource
from mfactory_core.jobs.activity import ActivityStore
from mfactory_core.jobs.engine import by_a_person, move, outcomes, pr_closed, start, stop
from mfactory_core.jobs.inputs import input_text, latest_files, without_proposal
from mfactory_core.jobs.model import (
    CI_NOTE,
    EFFORTS,
    JOBS_STEP,
    PRIORITIES,
    REMOTE_NOTE,
    SUB_JOBS,
    Effort,
    HistoryEntry,
    Job,
    JobConflictError,
    JobError,
    JobFile,
    JobNotFoundError,
    JobPausedError,
    OutcomeError,
    Priority,
    Ticket,
    job_key,
    waited_job,
)
from mfactory_core.jobs.picks import offer
from mfactory_core.jobs.proposals import APPROVE, Proposal, proposed, source_file
from mfactory_core.jobs.questions import MAX_QUESTION_CHARS, MAX_QUESTIONS, Question, QuestionError, QuestionStore
from mfactory_core.jobs.store import JobStore, JobStoreError, JobStoreState, history_to_json
from mfactory_core.jobs.sub_jobs import ONE_ANSWER, results
from mfactory_core.jobs.trace import REMOTE_MODEL, Run, TraceEvent
from mfactory_core.pipes.model import Pipeline, Step
from mfactory_core.pipes.report import graph_view
from mfactory_core.pipes.resolve import pipeline_from_declaration
from mfactory_core.redact import Redactor
from mfactory_core.users.model import team_holder


def _known(effort: Effort) -> Effort:
    """The effort, checked: a model may have written it. Raises JobError."""
    if effort not in EFFORTS:
        raise JobError(f'"{effort}" is no effort: it is one of {", ".join(EFFORTS)}')
    return effort


class JobService:
    def __init__(self, source: DashboardSource, state: JobStoreState, redact: Redactor | None = None) -> None:
        """``redact`` masks the secrets in a question before it is kept; without it, only what looks like one."""
        self._source: DashboardSource = source
        self._state: JobStoreState = state
        self._redact: Redactor = redact or Redactor()

    @property
    def error(self) -> str | None:
        """Why there are no jobs to read: the database is not set up or cannot be reached. None when it is there."""
        return None if self._state.store is not None else self._state.error or "the database is not set up"

    @property
    def store(self) -> JobStore:
        if self._state.store is None:
            raise JobStoreError(self.error or "the database is not set up")
        return self._state.store

    @property
    def activity(self) -> ActivityStore | None:
        """The log of what people did to the jobs. None when there is no database."""
        return self._state.activity

    def create(
        self,
        project: str,
        pipe: str | None,
        title: str,
        text: str,
        priority: Priority = "normal",
        effort: Effort = "default",
    ) -> Job:
        """A job on the project's pipe as it is now. Raises ProjectNotFoundError, ProjectError, PipeNotFoundError."""
        pipeline: Pipeline = self._source.pipeline(project, pipe)
        made: Job = start(pipeline, project=project, title=title.strip(), text=text)
        made = replace(made, priority=priority, effort=_known(effort))
        created: Job | None = self.store.create(made)
        assert created is not None  # only a job from an issue can be refused
        return created

    def create_from_issue(self, project: str, pipe: str | None, ticket: Ticket) -> Job | None:
        """A job from a GitHub issue or a Jira ticket, with its text copied now. None when it already has a job.

        Raises what ``create`` raises. Later edits to the issue do not change the job.
        """
        pipeline: Pipeline = self._source.pipeline(project, pipe)
        title: str = ticket.title.strip() or f"Issue {ticket.ref.key}"
        return self.store.create(start(pipeline, project=project, title=title, text=ticket.text, issue=ticket.ref))

    def open_sub_job(
        self,
        job_id: int,
        pipe: str | None,
        title: str,
        text: str,
        assignee: str,
        by: str,
        priority: Priority | None = None,
        effort: Effort | None = None,
    ) -> Job:
        """A job opened for another one of the project, which waits for it, and for the sub jobs it already waits for,
        until all are ``done``. With no ``pipe`` a person answers it once and no agent runs. With no ``priority``
        or ``effort`` it has its parent's. Returns the new job.

        ``by`` is the username of who asks, "" with sign-in off. Who may be assigned is the caller's to check. Raises
        JobError for a job that has finished, is itself a sub job or waits for something else, and what ``create``
        raises.
        """
        parent: Job = self.get(job_id)
        if not parent.open:
            raise OutcomeError(f"job {job_key(job_id)} has finished ({parent.status})")
        if parent.parent_id is not None:
            raise JobError(f"job {job_key(job_id)} is itself a sub job: it cannot open others")
        if parent.step_type == JOBS_STEP:
            raise JobError(f'the step "{parent.step}" opens its own sub jobs. Add yours at another step')
        if parent.waiting_for not in ("", SUB_JOBS):
            raise JobPausedError(f"job {job_key(job_id)} already waits for something else. Let it go on first")
        if not title.strip():
            raise JobError("a sub job needs a title")
        pipeline: Pipeline = ONE_ANSWER if pipe is None else self._source.pipeline(parent.project, pipe)
        job: Job = start(pipeline, project=parent.project, title=title.strip(), text=text.strip())
        if not job.open:
            raise JobError(f'the pipe "{pipeline.name}" has no step switched on: there is nothing to wait for')
        job = replace(
            job,
            assignee=assignee,
            parent_id=job_id,
            holds_parent=True,
            priority=priority or parent.priority,
            effort=effort or parent.effort,
        )
        return self.store.create_sub_job(job, by, datetime.now(UTC))

    def proposed(self, job: Job) -> list[Proposal]:
        """The sub jobs the agent before the job's step proposed: they open when the step is approved."""
        return proposed(job, self.pipeline(job), self.files(job.id))

    def _open_proposed(self, job: Job, agreed: Sequence[Proposal]) -> list[tuple[Job, list[JobFile]]]:
        """The sub jobs to store with the approval of ``job``: a person answers each, and no agent runs."""
        file: JobFile | None = source_file(job, self.pipeline(job), self.files(job.id))
        given: list[JobFile] = []
        if file is not None:
            given = [JobFile(file.name, "", without_proposal(file.body), datetime.now(UTC))]
        owners: dict[str, str] = self._source.project_teams() or {}
        opened: list[tuple[Job, list[JobFile]]] = []
        for each in agreed:
            # A project no longer followed: keep the work in this one, for a person to give to someone.
            project: str = each.project if each.project in owners else job.project
            team: str = each.team or owners.get(each.project, "")
            made: Job = start(ONE_ANSWER, project=project, title=each.title, text=each.text)
            holder: str = team_holder(team) if team else ""
            made = replace(
                made,
                assignee=holder,
                parent_id=job.id,
                holds_parent=True,
                priority=job.priority,
                effort=job.effort,
            )
            opened.append((made, given))
        return opened

    def can_run_pipe(self, job: Job) -> bool:
        """Whether ``run_pipe`` may be asked for the job: a sub job that waits for its one answer."""
        return job.open and job.parent_id is not None and job.pipe == ONE_ANSWER.name and not job.waiting_for

    def run_pipe(self, job_id: int, pipe: str | None, by: str | None = None, by_name: str = "") -> Job:
        """Let agents do a sub job that waits for a person's answer: it starts over on a pipe of its project (the
        default one when not named), and its parent waits for it as before. Who may ask is the caller's to check."""
        job: Job = self.get(job_id)
        if not self.can_run_pipe(job):
            raise JobError(f"job {job_key(job_id)} is no sub job that waits for one answer: it cannot change its pipe")
        pipeline: Pipeline = self._source.pipeline(job.project, pipe)
        if any(step.type == JOBS_STEP and step.enabled for step in pipeline.steps.values()):
            raise JobError(f'the pipe "{pipeline.name}" opens sub jobs, and a sub job cannot')
        now: datetime = datetime.now(UTC)
        begun: Job = start(pipeline, project=job.project, title=job.title, text=job.text, at=now)
        if not begun.open:
            raise JobError(f'the pipe "{pipeline.name}" has no step switched on')
        chosen = HistoryEntry(
            step=job.step,
            outcome=None,
            to=pipeline.start,
            at=now,
            reason=f"runs the pipe {pipeline.name}",
            by=by,
            by_name=by_name,
        )
        return self.store.restart(
            replace(
                job,
                pipe=begun.pipe,
                pipe_digest=begun.pipe_digest,
                pipe_declaration=begun.pipe_declaration,
                status=begun.status,
                step=begun.step,
                step_type=begun.step_type,
                taken=begun.taken,
                history=(*job.history, chosen, *begun.history),
                attempts=0,
                note="",
            )
        )

    def sub_jobs(self, job_id: int) -> list[Job]:
        """The job's sub jobs, oldest first."""
        return self.store.sub_jobs(job_id)

    def waits_at_jobs_step(self, job: Job) -> bool:
        """Whether the job waits for the sub jobs its ``jobs`` step opened. Then the step's outcome may be reported
        before they end, by who may answer the step, and ``resume`` is refused: anyone who sees the job may ask it."""
        if job.step_type != JOBS_STEP or job.waiting_for != SUB_JOBS:
            return False
        return any(sub.holds_parent and sub.parent_version is not None for sub in self.sub_jobs(job.id))

    def _results(self, job: Job) -> JobFile:
        found = [(sub, self.files(sub.id)) for sub in self.sub_jobs(job.id)]
        return results(job.step, found, datetime.now(UTC))

    def parent(self, job: Job) -> Job | None:
        """The job this one is a sub job of."""
        return None if job.parent_id is None else self.get(job.parent_id)

    def get(self, job_id: int) -> Job:
        job: Job | None = self.store.get(job_id)
        if job is None:
            raise JobNotFoundError(f"there is no job {job_key(job_id)}")
        return job

    def named(self, job_ids: Collection[int]) -> dict[int, Job]:
        """The jobs with those ids, by id. One that is not there is left out."""
        return {job.id: job for job in self.store.named(job_ids)}

    def jobs(
        self,
        project: str | None = None,
        status: str | None = None,
        limit: int = 100,
        projects: Collection[str] | None = None,
        held_by: Collection[str] | None = None,
        also_held_by: Collection[str] = (),
    ) -> list[Job]:
        """The newest jobs, narrowed as ``JobStore.jobs`` says."""
        return self.store.jobs(project, status, limit, projects, held_by, also_held_by)

    def assign(self, job_id: int, holder: str) -> Job:
        """Assign the job to a user or team, or with "" to nobody. Who may be assigned is the caller's to check."""
        self.get(job_id)  # raises for a job that is not there
        self.store.assign(job_id, holder)
        return self.get(job_id)

    def prioritize(self, job_id: int, priority: Priority) -> Job:
        """Say how urgent the job is. Its sub jobs keep theirs. Raises OutcomeError for a job that has finished."""
        job: Job = self.get(job_id)
        if not job.open:
            raise OutcomeError(f"job {job_key(job_id)} has finished ({job.status})")
        if priority not in PRIORITIES:  # a model may have written it
            raise JobError(f'"{priority}" is no priority: it is one of {", ".join(PRIORITIES)}')
        self.store.prioritize(job_id, priority)
        return self.get(job_id)

    def set_effort(self, job_id: int, effort: Effort) -> Job:
        """Say how hard the job's agents think, from the next run on: one at work keeps what it started with. Its sub
        jobs keep theirs. Raises OutcomeError for a job that has finished."""
        job: Job = self.get(job_id)
        if not job.open:
            raise OutcomeError(f"job {job_key(job_id)} has finished ({job.status})")
        self.store.set_effort(job_id, _known(effort))
        return self.get(job_id)

    def wait(self, job_id: int, holder: str, reason: str, by: str) -> Job:
        """Make the job wait for a user, a team or another job (``job:<id>``): its assignee stays, and nothing moves it
        until ``resume``, or until the other job is ``done``.

        ``by`` is the username of who asks, "" with sign-in off. Who may be waited for is the caller's to check. Raises
        JobError for a job that has finished, without a holder or (but for a job) a reason, and for a job waited for
        that has finished or waits for this one, itself or through others.
        """
        job: Job = self.get(job_id)
        if not job.open:
            raise OutcomeError(f"job {job_key(job_id)} has finished ({job.status})")
        if job.waiting_for == SUB_JOBS:
            raise JobPausedError(f"job {job_key(job_id)} waits for its sub jobs. Let it go on first")
        target: int | None = waited_job(holder)
        if not holder or (target is None and not reason.strip()):
            raise JobError("say who the job waits for, and why")
        if target is not None:
            self._check_waitable(job_id, target)
        self.store.wait(job_id, holder, reason.strip(), by, datetime.now(UTC))
        return self.get(job_id)

    def _check_waitable(self, job_id: int, target: int) -> None:
        other: Job = self.get(target)
        if not other.open:
            raise JobError(f"job {job_key(target)} has finished ({other.status}): there is nothing to wait for")
        seen: set[int] = set()
        todo: list[int] = [target]
        while todo:
            following: int = todo.pop()
            if following == job_id:
                raise JobError(f"job {job_key(target)} is this job, or waits for it: neither would ever go on")
            if following in seen:
                continue
            seen.add(following)
            holder: str = self.get(following).waiting_for
            if holder == SUB_JOBS:
                todo += [sub.id for sub in self.sub_jobs(following) if sub.holds_parent and sub.open]
            elif (next_job := waited_job(holder)) is not None:
                todo.append(next_job)

    def resume(self, job_id: int, text: str = "") -> Job:
        """The wait is over. ``text`` is saved as ``waiting.md``, which later steps read, and so is how its sub jobs
        stand when it waited for them. Raises JobError for a job that does not wait."""
        job: Job = self.get(job_id)
        if not job.waiting_for:
            raise JobError(f"job {job_key(job_id)} does not wait for anyone")
        if self.waits_at_jobs_step(job):
            raise JobError(f'the step "{job.step}" waits for its sub jobs. Report PASS or FAIL to go on without them')
        body: str = text.strip()
        written: list[JobFile] = []
        if body:
            why: str = f": {job.waiting_reason}" if job.waiting_reason else ""
            body = f"The job waited{why}\n\nWhen it went on, this was written:\n\n{body}"
            written.append(JobFile("waiting.md", job.step, body, datetime.now(UTC)))
        if job.waiting_for == SUB_JOBS:
            written.append(self._results(job))
        self.store.resume(job_id, written)
        return self.get(job_id)

    def files(self, job_id: int) -> list[JobFile]:
        return self.store.files(job_id)

    def file(self, job_id: int, name: str) -> JobFile:
        """The newest file of that name."""
        for file in reversed(self.store.files(job_id)):
            if file.name == name:
                return file
        raise JobNotFoundError(f"job {job_key(job_id)} has no file {name}")

    def runs(self, job_id: int) -> list[Run]:
        """The tries of the job's steps, oldest first. None when the trace is not kept (no database)."""
        traces = self._state.traces
        return [] if traces is None else traces.runs(job_id)

    def run(self, job_id: int, run_id: int) -> Run:
        """One of the job's runs. Raises JobNotFoundError when the job has no such run."""
        traces = self._state.traces
        found: Run | None = None if traces is None else traces.run(run_id)
        if found is None or found.job_id != job_id:
            raise JobNotFoundError(f"job {job_key(job_id)} has no run {run_id}")
        return found

    def events(self, run_id: int, after_rev: int = 0, limit: int = 1000) -> list[TraceEvent]:
        """The events of a run (see ``run``) that changed after ``after_rev``."""
        traces = self._state.traces
        return [] if traces is None else traces.events(run_id, after_rev, limit)

    # ---- questions to an agent about its run ----

    @property
    def _questions(self) -> QuestionStore:
        if self._state.questions is None:
            raise JobStoreError(self.error or "questions are not kept")
        return self._state.questions

    def ask(
        self, job_id: int, question: str, by: str = "", step: str | None = None, conversation: int | None = None
    ) -> Question:
        """Ask the agent of the latest run of ``step`` (of any step when None) about that run. A worker answers.

        With ``conversation`` the question goes on with that one, about the run it began with. ``by`` is the username
        of who asks. Who may ask is the caller's to check. Raises JobNotFoundError, and QuestionError for a question
        that cannot be asked. The worker finds what only it can tell: that the agent is gone, or its model has no key.
        """
        self.get(job_id)  # raises for a job that is not there
        text: str = question.strip()
        if not text:
            raise QuestionError("a question needs some text")
        if len(text) > MAX_QUESTION_CHARS:
            raise QuestionError(f"a question has at most {MAX_QUESTION_CHARS} characters, and this one has {len(text)}")
        run: Run = self._asked_run(job_id, step, conversation)
        if run.model.startswith(REMOTE_MODEL):
            raise QuestionError(f"{run.agent} runs elsewhere: the platform cannot ask it about the step {run.step}")
        # Two questions at the same moment can go one over the cap, which is only there to bound the cost.
        if self._questions.count(job_id) >= MAX_QUESTIONS:
            raise QuestionError(f"job {job_key(job_id)} was asked {MAX_QUESTIONS} questions, the most a job takes")
        return self._questions.ask(job_id, run.id, by, self._redact(text), conversation)

    def _asked_run(self, job_id: int, step: str | None, conversation: int | None) -> Run:
        """The run a question is about."""
        if conversation is None:
            found: list[Run] = [run for run in self.runs(job_id) if step is None or run.step == step]
            if not found:
                where: str = f"the step {step}" if step is not None else "any step"
                raise QuestionError(f"no agent has run {where} of job {job_key(job_id)}")
            return found[-1]
        earlier: list[Question] = self._questions.conversation(conversation)
        if not earlier or earlier[0].job_id != job_id:
            raise JobNotFoundError(f"job {job_key(job_id)} has no conversation {conversation}")
        if earlier[-1].open:
            raise QuestionError(f"conversation {conversation} already has a question without an answer")
        run: Run = self.run(job_id, earlier[0].run_id)
        if step is not None and step != run.step:
            raise QuestionError(f"conversation {conversation} is about the step {run.step}, not {step}")
        return run

    def question(self, job_id: int, question_id: int) -> Question:
        """One of the job's questions, with its answer when it has one."""
        found: Question | None = self._questions.get(question_id)
        if found is None or found.job_id != job_id:
            raise JobNotFoundError(f"job {job_key(job_id)} has no question {question_id}")
        return found

    def pipeline(self, job: Job) -> Pipeline:
        """The pipe the job started with, not the project's pipe as it is now."""
        return pipeline_from_declaration(job.pipe, job.pipe_declaration, f"job {job.key}")

    def report(
        self,
        job_id: int,
        step: str,
        outcome: str,
        text: str = "",
        by: str | None = None,
        by_name: str = "",
        sub_jobs: Sequence[Proposal] | None = None,
    ) -> Job:
        """The job's ``step`` ended with ``outcome``. ``text`` is saved as ``<step>.md``, which later steps read.
        ``by_name`` is the name to show for ``by``, when that is an id.

        With an approval the sub jobs an agent proposed open, and the job waits for them: ``sub_jobs`` as the person
        left them, or all of them when None.

        Raises JobNotFoundError, JobPausedError (the job waits for someone), JobConflictError (the job has moved on
        from ``step``, or was moved meanwhile) and
        OutcomeError (the step does not take that outcome).
        """
        job: Job = self.get(job_id)
        early: bool = self.waits_at_jobs_step(job)
        if job.waiting_for and not early:
            why: str = f": {job.waiting_reason}" if job.waiting_reason else ""
            raise JobPausedError(f"job {job_key(job_id)} waits{why}. It takes no outcome until it goes on")
        if step != job.step:
            raise JobConflictError(f"job {job_key(job_id)} has moved on: it is at {job.step} now")
        moved: Job = move(job, self.pipeline(job), outcome.strip(), by=(by or "").strip() or None, by_name=by_name)
        body: str = text.strip()
        written: list[JobFile] = [JobFile(f"{step}.md", step, body, datetime.now(UTC))] if body else []
        if early:
            written.append(self._results(job))
        opened: list[tuple[Job, list[JobFile]]] = []
        offered: list[Proposal] = self.proposed(job) if outcome.strip() == APPROVE and moved.open else []
        if sub_jobs and not offered:
            raise JobError("only the approval of a step whose agent proposed sub jobs opens them")
        if offered:
            opened = self._open_proposed(job, offered if sub_jobs is None else sub_jobs)
        return self.store.save(moved, written, opened)

    def pr_closed(self, job_id: int, step: str, reason: str, by: str | None = None) -> Job:
        """The job's pull request was closed without merging: the job takes ``REJECT`` where its step has it, else it
        is rejected. Raises JobNotFoundError, JobConflictError (the job has moved on from ``step``) and OutcomeError.
        """
        job: Job = self.get(job_id)
        if step != job.step:
            raise JobConflictError(f"job {job_key(job_id)} has moved on: it is at {job.step} now")
        return self.store.save(pr_closed(job, self.pipeline(job), reason=reason, by=by))

    def stop(self, job_id: int, reason: str, by: str | None = None, by_name: str = "") -> Job:
        """End the job as ``rejected``, also while it waits for someone. An agent at work on it finishes its step, and
        the result is dropped. Its sub jobs go on, and so does its pull request. Who may ask is the caller's to check.

        Raises JobNotFoundError, JobError (no reason), OutcomeError (it has finished) and JobConflictError.
        """
        job: Job = self.get(job_id)
        if not reason.strip():
            raise JobError("say why the job is stopped")
        return self.store.save(stop(job, self.pipeline(job), reason=reason.strip(), by=by, by_name=by_name))

    def input_for(self, job: Job) -> str:
        """What an agent at the job's step is given: the request, then what the earlier steps wrote."""
        pipeline: Pipeline = self.pipeline(job)
        step: Step | None = pipeline.steps.get(job.step)
        reads: list[str] | None = None if step is None else step.options.get("reads")
        return input_text(job, self.files(job.id), self.parent(job), offer(pipeline, job.step), reads)

    # ---- the shapes the API and the tools answer ----

    @staticmethod
    def summary(job: Job) -> dict[str, Any]:
        """What a table of jobs shows of one job."""
        decided: HistoryEntry | None = job.decisions[-1] if job.decisions else None
        return {
            "id": job.id,
            "key": job.key,
            "number": job.number,
            "issue": None
            if job.issue is None
            else {
                "source": job.issue.source,
                "key": job.issue.key,
                "number": job.issue.number,
                "url": job.issue.url,
                "author": job.issue.author,
                "author_name": job.issue.author_name,
            },
            "project": job.project,
            "pipe": job.pipe,
            "title": job.title,
            "status": job.status,
            "step": job.step,
            "step_type": job.step_type,
            "branch": job.branch,
            "pr": None if job.pr_number is None else {"number": job.pr_number, "url": job.pr_url},
            "note": job.note,
            "with_remote": job.status == "running" and job.note.startswith(REMOTE_NOTE),
            "waiting_for_ci": job.status == "running" and job.note.startswith(CI_NOTE),
            "issue_note": job.issue_note,
            "attempts": job.attempts,
            "assignee": job.assignee,
            "priority": job.priority,
            "effort": job.effort,
            "waiting_for": job.waiting_for,
            "waiting_reason": job.waiting_reason,
            "waiting_by": job.waiting_by,
            "waiting_since": job.waiting_since.isoformat() if job.waiting_since else None,
            "parent_id": job.parent_id,
            "working": job.working,
            "decided": None
            if decided is None
            else {"outcome": decided.outcome, "step": decided.step, "by": decided.by, "by_name": decided.by_name},
            "created_at": job.created_at.isoformat(),
            "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        }

    @staticmethod
    def steps(job: Job) -> list[str]:
        """The steps of the job's pipe that are switched on, in the pipe's order.

        Read from the declaration as it is kept, without rebuilding the pipe: one job whose pipe no longer builds
        must not break a list of jobs.
        """
        declared: dict[str, Any] = dict(job.pipe_declaration.get("steps") or {})
        return [name for name, step in declared.items() if step.get("enabled", True)]

    @staticmethod
    def run_json(run: Run) -> dict[str, Any]:
        return {
            "id": run.id,
            "step": run.step,
            "visit": run.visit,
            "attempt": run.attempt,
            "agent": run.agent,
            "model": run.model,
            "worker": run.worker,
            "status": run.status,
            "outcome": run.outcome,
            "error": run.error,
            "started_at": run.started_at.isoformat(),
            "ended_at": run.ended_at.isoformat() if run.ended_at else None,
            "usage": None
            if run.usage is None
            else {
                "input_tokens": run.usage.input_tokens,
                "output_tokens": run.usage.output_tokens,
                "cache_read_tokens": run.usage.cache_read_tokens,
                "cache_write_tokens": run.usage.cache_write_tokens,
            },
            "cost_usd": None if run.cost is None else float(run.cost),
            "events_removed_at": run.events_removed_at.isoformat() if run.events_removed_at else None,
            "remote": run.model.startswith(REMOTE_MODEL),
        }

    @staticmethod
    def event_json(event: TraceEvent) -> dict[str, Any]:
        return {
            "seq": event.seq,
            "rev": event.rev,
            "at": event.at.isoformat(),
            "kind": event.kind,
            "data": dict(event.data),
        }

    def detail(self, job: Job, files: list[JobFile], runs: Sequence[Run] = ()) -> dict[str, Any]:
        """One job in full: its history, its runs, its files, what its step takes now, and its pipe's graph."""
        pipeline: Pipeline = self.pipeline(job)
        step = pipeline.steps.get(job.step)
        options: dict[str, Any] = dict(step.options) if step is not None else {}
        return self.summary(job) | {
            "text": job.text,
            "pipe_digest": job.pipe_digest,
            "version": job.version,
            "taken": dict(job.taken),
            "history": history_to_json(job.history),
            "runs": [self.run_json(run) for run in runs],
            "outcomes": outcomes(job, pipeline),
            "waits_at_jobs_step": self.waits_at_jobs_step(job),
            "head_sha": job.head_sha,
            # ``waiting`` also holds for a step a worker gave to a person (``hand_over``).
            "manual": step is not None
            and job.open
            and step.type != "human"
            and (job.status == "waiting" or by_a_person(step)),
            "who": options.get("who"),
            "ask": options.get("ask"),
            "shows": options.get("shows"),
            "files": [{"name": f.name, "step": f.step, "at": f.at.isoformat()} for f in latest_files(files)],
            "graph": graph_view(pipeline),
        }
