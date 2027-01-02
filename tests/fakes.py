"""Stand-ins the tests share. ``tests/`` is on the import path, so a test does ``from fakes import MemoryJobStore``."""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from mfactory_core.budgets import Cap, Spent
from mfactory_core.budgets import Via as BudgetVia
from mfactory_core.jobs import (
    ABANDONED,
    PRIORITIES,
    SUB_JOBS,
    Activity,
    Asked,
    Effort,
    EventKind,
    Job,
    JobConflictError,
    JobFile,
    Outgoing,
    Priority,
    Question,
    Run,
    RunClosedError,
    RunStatus,
    TraceEvent,
    Via,
)
from mfactory_core.jobs.activity import Action
from mfactory_core.jobs.comments import NOTE_PREFIX, TRACKERS, due
from mfactory_core.jobs.sub_jobs import ends_wait, results
from mfactory_core.planner import (
    Conversation,
    Finding,
    FindingStatus,
    Message,
    MessageSource,
    PlannerCall,
    Schedule,
    SeenTask,
    Task,
)
from mfactory_core.planner.findings import FindingKind
from mfactory_core.usage import TokenUsage
from mfactory_core.users import ApiToken, AuditAction, AuditEntry, AuditVia, Desk, Member, Team, User


class MemoryJobStore:
    """JobStore in memory, with the same version check and claim rules as PostgreSQL's."""

    def __init__(self, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.rows: dict[int, Job] = {}
        self.written: dict[int, list[JobFile]] = {}
        self.due: dict[int, datetime] = {}
        self.claims: dict[int, tuple[str, datetime]] = {}
        self.comments: list[Outgoing] = []
        self.written_comments: dict[int, int | None] = {}  # outbox id -> the comment's id on GitHub
        self.moved: dict[int, int] = {}  # job id -> the version its ticket was last seen to for
        self._clock = clock

    def create(self, job: Job) -> Job | None:
        if job.issue is not None and any(
            j.project == job.project and j.issue and (j.issue.source, j.issue.key) == (job.issue.source, job.issue.key)
            for j in self.rows.values()
        ):
            return None  # as the unique index on (project, issue_source, issue_key)
        number: int = 1 + sum(1 for j in self.rows.values() if j.project == job.project)
        private: bool = job.parent_id is not None and self.rows[job.parent_id].private_text
        job = replace(job, id=len(self.rows) + 1, number=number, version=1, private_text=private)
        self.rows[job.id] = job
        self.due[job.id] = self._clock()
        self._enqueue(job)
        return job

    def create_sub_job(self, job: Job, by: str, at: datetime) -> Job:
        assert job.parent_id is not None
        created: Job | None = self.create(job)
        assert created is not None
        if not self.rows[job.parent_id].waiting_for:
            self.wait(job.parent_id, SUB_JOBS, "", by, at)
        return created

    def open_sub_jobs(
        self, job: Job, worker: str, opened: Sequence[tuple[Job, Sequence[JobFile]]], at: datetime
    ) -> None:
        kept: Job = self.rows[job.id]
        if kept.version != job.version or kept.waiting_for or self.claims[job.id][0] != worker:
            raise JobConflictError(f"job {job.id} was moved by someone else since it was read: read it again")
        for new, files in opened:
            created: Job | None = self.create(new)
            assert created is not None
            self.written[created.id] = list(files)
        self.wait(job.id, SUB_JOBS, "", "", at)
        self.rows[job.id] = replace(self.rows[job.id], attempts=0, note="")
        del self.claims[job.id]

    def sub_jobs(self, job_id: int) -> list[Job]:
        return [self._read(j) for j in self.rows.values() if j.parent_id == job_id]

    def _read(self, job: Job) -> Job:
        """As PostgreSQL's columns read it: ``working`` while a claim has not run out."""
        held: tuple[str, datetime] | None = self.claims.get(job.id)
        return replace(job, working=held is not None and held[1] >= self._clock())

    def get(self, job_id: int) -> Job | None:
        job: Job | None = self.rows.get(job_id)
        return None if job is None else self._read(job)

    def named(self, job_ids: Collection[int]) -> list[Job]:
        return [self._read(job) for job in self.rows.values() if job.id in job_ids]

    def assign(self, job_id: int, holder: str) -> None:
        self.rows[job_id] = replace(self.rows[job_id], assignee=holder)

    def prioritize(self, job_id: int, priority: Priority) -> None:
        self.rows[job_id] = replace(self.rows[job_id], priority=priority)

    def set_effort(self, job_id: int, effort: Effort) -> None:
        self.rows[job_id] = replace(self.rows[job_id], effort=effort)

    def wait(self, job_id: int, holder: str, reason: str, by: str, at: datetime) -> None:
        self.rows[job_id] = replace(
            self.rows[job_id], waiting_for=holder, waiting_reason=reason, waiting_by=by, waiting_since=at
        )

    def resume(self, job_id: int, files: Sequence[JobFile] = ()) -> None:
        self.rows[job_id] = replace(
            self.rows[job_id], waiting_for="", waiting_reason="", waiting_by="", waiting_since=None
        )
        for sub in self.sub_jobs(job_id):
            self.rows[sub.id] = replace(self.rows[sub.id], holds_parent=False)
        self.written.setdefault(job_id, []).extend(files)

    def jobs(
        self,
        project: str | None = None,
        status: str | None = None,
        limit: int = 100,
        projects: Collection[str] | None = None,
        held_by: Collection[str] | None = None,
        also_held_by: Collection[str] = (),
    ) -> list[Job]:
        return [
            self._read(j)
            for j in reversed(self.rows.values())
            if project in (None, j.project)
            and status in (None, j.status)
            and (projects is None or j.project in projects or {j.assignee, j.waiting_for} & set(also_held_by))
            and (held_by is None or {j.assignee, j.waiting_for} & set(held_by))
        ]

    def restart(self, job: Job) -> Job:
        if self.rows[job.id].version != job.version or self.rows[job.id].waiting_for:
            raise JobConflictError(f"job {job.id} was moved by someone else since it was read: read it again")
        self.rows[job.id] = replace(job, version=job.version + 1)
        self.due[job.id] = self._clock()
        return self.rows[job.id]

    def save(
        self, job: Job, files: Sequence[JobFile] = (), opened: Sequence[tuple[Job, Sequence[JobFile]]] = ()
    ) -> Job:
        if self.rows[job.id].version != job.version:
            raise JobConflictError(f"job {job.id} was moved by someone else since it was read: read it again")
        kept: Job = self.rows[job.id]  # as PostgreSQL's UPDATE, which leaves who holds the job
        self.rows[job.id] = replace(
            job,
            version=job.version + 1,
            working=False,
            assignee=kept.assignee,
            priority=kept.priority,
            effort=kept.effort,
            private_text=kept.private_text,
            waiting_for=kept.waiting_for if job.open else "",
            waiting_reason=kept.waiting_reason if job.open else "",
            waiting_by=kept.waiting_by if job.open else "",
            waiting_since=kept.waiting_since if job.open else None,
        )
        self.written.setdefault(job.id, []).extend(files)
        own: list[Job] = [j for j in self.sub_jobs(job.id) if j.holds_parent and j.parent_version is not None]
        if own:
            self.resume(job.id)
        for new, given in opened:
            created: Job | None = self.create(new)
            assert created is not None
            self.written[created.id] = list(given)
            self.wait(job.id, SUB_JOBS, "", "", self._clock())
        if job.status == "done":
            for waiting in [j.id for j in self.rows.values() if j.waiting_for == f"job:{job.id}"]:
                self.resume(waiting)
                self.due[waiting] = self._clock()
        parent: Job | None = None if job.parent_id is None else self.rows[job.parent_id]
        if not job.open and parent is not None and parent.waiting_for == SUB_JOBS:
            siblings: list[Job] = self.sub_jobs(parent.id)
            if ends_wait(siblings):
                found = [(j, self.files(j.id)) for j in siblings]
                self.resume(parent.id, [results(parent.step, found, self._clock())])
        self.due[job.id] = self._clock()
        self.claims.pop(job.id, None)
        self._enqueue(self.rows[job.id])
        return self.rows[job.id]

    def _enqueue(self, job: Job) -> None:
        """As PostgreSQL's: a move of a job from an issue to a human step, or to its end, owes its issue a comment."""
        owed = due(job, self.written.get(job.id, []))
        if owed is not None and job.issue is not None:
            number: int = len(self.comments) + 1
            self.comments.append(
                Outgoing(number, job.id, job.version, owed[0], owed[1], f"token{number}", job.project,
                         job.issue.source, job.issue.key, self._clock())
            )

    def outbox(self, limit: int = 50) -> list[Outgoing]:
        return [c for c in self.comments if c.id not in self.written_comments][:limit]

    def sent(self, outgoing_id: int, comment_id: int | None = None) -> None:
        self.written_comments[outgoing_id] = comment_id
        entry: Outgoing = self.comments[outgoing_id - 1]
        job: Job = self.rows[entry.job_id]
        if job.version == entry.version and job.note.startswith(NOTE_PREFIX):
            self.rows[job.id] = replace(job, note="")

    def failed(self, outgoing_id: int, error: str, *, final: bool = False) -> None:
        entry: Outgoing = self.comments[outgoing_id - 1]
        if final:
            self.written_comments[outgoing_id] = None
        elif self.rows[entry.job_id].version == entry.version:
            note: str = f"{NOTE_PREFIX}{TRACKERS[entry.issue_source]}: {error}"
            self.rows[entry.job_id] = replace(self.rows[entry.job_id], note=note)

    def files(self, job_id: int) -> list[JobFile]:
        return list(self.written.get(job_id, []))

    def claim(self, worker: str, step_types: Sequence[str], lease_seconds: float) -> Job | None:
        now: datetime = self._clock()
        # as PostgreSQL's ORDER BY
        for job in sorted(
            self.rows.values(), key=lambda j: (PRIORITIES.index(j.priority), self.due[j.id], j.id)
        ):
            held: tuple[str, datetime] | None = self.claims.get(job.id)
            if (
                job.status == "running"
                and not job.waiting_for
                and job.step_type in step_types
                and self.due[job.id] <= now
                and (held is None or held[1] < now)
            ):
                self.claims[job.id] = (worker, now + timedelta(seconds=lease_seconds))
                self.rows[job.id] = job = replace(job, attempts=job.attempts + 1)
                return self._read(job)
        return None

    def renew(self, job_id: int, worker: str, lease_seconds: float) -> bool:
        held: tuple[str, datetime] | None = self.claims.get(job_id)
        if held is None or held[0] != worker:
            return False
        self.claims[job_id] = (worker, self._clock() + timedelta(seconds=lease_seconds))
        return True

    def release(self, job_id: int, worker: str, *, note: str, run_after: datetime, attempts: int) -> None:
        held: tuple[str, datetime] | None = self.claims.get(job_id)
        if held is None or held[0] != worker:
            return
        self.rows[job_id] = replace(self.rows[job_id], note=note, attempts=attempts)
        self.due[job_id] = run_after
        del self.claims[job_id]

    def record(self, job_id: int, worker: str, **made: str | int | None) -> bool:
        held: tuple[str, datetime] | None = self.claims.get(job_id)
        if held is None or held[0] != worker:
            return False
        given = {key: value for key, value in made.items() if value is not None}
        self.rows[job_id] = replace(self.rows[job_id], **given)
        return True

    def keep_text_private(self, job_id: int) -> None:
        self.rows[job_id] = replace(self.rows[job_id], private_text=True)

    def asked(self, job: Job) -> Asked | None:
        for entry in self.comments:
            here: bool = (entry.job_id, entry.version, entry.kind) == (job.id, job.version, "ask")
            if here and entry.id in self.written_comments:
                return Asked(self.written_comments[entry.id], entry.created_at)
        return None

    def ticketed(self, keys: Sequence[str]) -> set[str]:
        found = {job.issue.key for job in self.rows.values() if job.issue and job.issue.source == "jira"}
        return found & set(keys)

    def issued(self, project: str, source: str, keys: Sequence[str]) -> set[str]:
        jobs = (job for job in self.rows.values() if job.project == project)
        found = {job.issue.key for job in jobs if job.issue and job.issue.source == source}
        return found & set(keys)

    def unmoved(self, project: str) -> list[Job]:
        return [
            job for job in self.rows.values()
            if job.project == project and job.issue is not None and job.issue.source == "jira"
            and self.moved.get(job.id) != job.version
        ]

    def ticket_moved(self, job: Job, note: str = "") -> None:
        self.moved[job.id] = job.version
        self.rows[job.id] = replace(self.rows[job.id], issue_note=note)


class MemoryTraceStore:
    """TraceStore in memory: runs and events with the same ``seq`` and ``rev`` rules as PostgreSQL's."""

    def __init__(self, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._runs: dict[int, Run] = {}
        self._events: dict[int, dict[int, TraceEvent]] = {}
        self._rev = 0
        self._clock = clock

    def _next_rev(self) -> int:
        self._rev += 1
        return self._rev

    def start_run(
        self, job_id: int, *, step: str, visit: int, attempt: int, agent: str, model: str, worker: str
    ) -> Run:
        for old in self.runs(job_id):
            if old.status == "running" and old.remote_task is None:
                self.finish_run(old.id, "failed", error=ABANDONED)
        run = Run(len(self._runs) + 1, job_id, step, visit, attempt, agent, model, worker, "running", self._clock())
        self._runs[run.id] = run
        self._events[run.id] = {}
        return run

    def set_remote_task(self, run_id: int, connection: str, task_id: str) -> None:
        self._open(run_id)
        self._runs[run_id] = replace(self._runs[run_id], remote_task=task_id, remote_connection=connection)

    def remote_runs(self) -> list[Run]:
        return [run for run in self._runs.values() if run.status == "running" and run.remote_task is not None]

    def _open(self, run_id: int) -> None:
        if self._runs[run_id].status != "running":
            raise RunClosedError(f"run {run_id} is not running")

    def append(self, run_id: int, kind: EventKind, data: Mapping[str, Any]) -> TraceEvent:
        self._open(run_id)
        events = self._events[run_id]
        event = TraceEvent(run_id, len(events), self._next_rev(), self._clock(), kind, dict(data))
        events[event.seq] = event
        return event

    def update(self, run_id: int, seq: int, data: Mapping[str, Any]) -> TraceEvent:
        self._open(run_id)
        event = replace(self._events[run_id][seq], rev=self._next_rev(), data=dict(data))
        self._events[run_id][seq] = event
        return event

    def finish_run(
        self,
        run_id: int,
        status: RunStatus,
        *,
        outcome: str | None = None,
        error: str = "",
        usage: TokenUsage | None = None,
        cost: Decimal | None = None,
    ) -> None:
        self._open(run_id)
        ended = self._clock()
        self._runs[run_id] = replace(
            self._runs[run_id], status=status, outcome=outcome, error=error, usage=usage, cost=cost, ended_at=ended
        )

    def set_usage(self, run_id: int, usage: TokenUsage, cost: Decimal | None) -> None:
        self._open(run_id)
        self._runs[run_id] = replace(self._runs[run_id], usage=usage, cost=cost)

    def prune(self, before: datetime) -> int:
        removed: int = 0
        for run in list(self._runs.values()):
            if run.ended_at is not None and run.ended_at < before and run.events_removed_at is None:
                removed += len(self._events[run.id])
                self._events[run.id] = {}
                self._runs[run.id] = replace(run, events_removed_at=self._clock())
        return removed

    def run(self, run_id: int) -> Run | None:
        return self._runs.get(run_id)

    def runs(self, job_id: int) -> list[Run]:
        return [run for run in self._runs.values() if run.job_id == job_id]

    def events(self, run_id: int, after_rev: int = 0, limit: int = 1000) -> list[TraceEvent]:
        found = sorted((e for e in self._events.get(run_id, {}).values() if e.rev > after_rev), key=lambda e: e.rev)
        return found[:limit]


class MemoryQuestionStore:
    """QuestionStore in memory."""

    def __init__(self) -> None:
        self.rows: dict[int, Question] = {}

    def ask(self, job_id: int, run_id: int, asked_by: str, question: str, conversation: int | None = None) -> Question:
        new: int = len(self.rows) + 1
        self.rows[new] = Question(new, job_id, run_id, conversation or new, asked_by, question, datetime.now(UTC))
        return self.rows[new]

    def get(self, question_id: int) -> Question | None:
        return self.rows.get(question_id)

    def conversation(self, conversation: int) -> list[Question]:
        return [q for q in self.rows.values() if q.conversation == conversation]

    def count(self, job_id: int) -> int:
        return sum(q.job_id == job_id for q in self.rows.values())

    def claim(self, worker: str) -> Question | None:
        found = next((q for q in self.rows.values() if q.status == "waiting"), None)
        if found is None:
            return None
        self.rows[found.id] = replace(found, status="working", worker=worker, started_at=datetime.now(UTC))
        return self.rows[found.id]

    def finish(self, question_id: int, worker: str, *, error: str = "", **kept: Any) -> bool:
        ended = datetime.now(UTC)
        status = "failed" if error else "answered"
        self.rows[question_id] = replace(self.rows[question_id], status=status, error=error, ended_at=ended, **kept)
        return True


class MemoryPlannerStore:
    """PlannerStore in memory."""

    def __init__(self) -> None:
        self.rows: dict[int, Message] = {}

    def ask(
        self,
        username: str,
        question: str,
        context: str = "",
        conversation: int | None = None,
        tz: str = "",
        source: MessageSource = "chat",
    ) -> Message:
        new: int = len(self.rows) + 1
        self.rows[new] = Message(new, conversation or new, username, context, question, datetime.now(UTC), tz=tz)
        self.rows[new] = replace(self.rows[new], source=source)
        return self.rows[new]

    def message(self, message_id: int) -> Message | None:
        return self.rows.get(message_id)

    def conversation(self, conversation: int) -> list[Message]:
        return [m for m in self.rows.values() if m.conversation == conversation]

    def conversations(self, username: str) -> list[Conversation]:
        chats = [m for m in self.rows.values() if m.username == username and m.source == "chat"]
        firsts = [m for m in chats if m.id == m.conversation]
        return [Conversation(m.id, m.question, m.asked_at) for m in reversed(firsts)]

    def add_scan(self) -> Message:
        scan: Message = replace(self.ask("", ""), source="scan")
        self.rows[scan.id] = scan
        return scan

    def last_scan(self, *, answered: bool = False) -> Message | None:
        scans = [m for m in self.rows.values() if m.source == "scan" and (not answered or m.status == "answered")]
        return scans[-1] if scans else None

    def claim(self, worker: str, source: MessageSource) -> Message | None:
        found = next((m for m in self.rows.values() if m.status == "waiting" and m.source == source), None)
        if found is None:
            return None
        self.rows[found.id] = replace(found, status="working", worker=worker)
        return self.rows[found.id]

    def progress(self, message_id: int, worker: str, calls: Sequence[PlannerCall]) -> None:
        self.rows[message_id] = replace(self.rows[message_id], calls=tuple(calls))

    def finish(self, message_id: int, worker: str, *, error: str = "", **kept: Any) -> bool:
        status = "failed" if error else "answered"
        ended = datetime.now(UTC)
        self.rows[message_id] = replace(self.rows[message_id], status=status, error=error, ended_at=ended, **kept)
        return True


class MemoryTaskStore:
    """A ``TaskStore`` in a dictionary, whose answers are in ``messages``."""

    def __init__(self, messages: MemoryPlannerStore) -> None:
        self.rows: dict[int, Task] = {}
        self._messages = messages

    def _asked(self, task_id: int) -> list[Message]:
        return [m for m in self._messages.rows.values() if m.task_id == task_id]

    def add(self, username: str, question: str, schedule: Schedule, next_due: datetime) -> Task:
        new: int = max(self.rows, default=0) + 1
        self.rows[new] = Task(new, username, question, schedule, True, next_due, None, datetime.now(UTC))
        return self.rows[new]

    def of(self, username: str) -> list[SeenTask]:
        mine = [task for task in self.rows.values() if task.username == username]
        return [SeenTask(task, next(iter(self._asked(task.id)[-1:]), None)) for task in mine]

    def save(self, task: Task) -> bool:
        self.rows[task.id] = task
        return True

    def delete(self, username: str, task_id: int) -> bool:
        return self.rows.pop(task_id, None) is not None

    def read(self, username: str, task_id: int) -> bool:
        for message in self._asked(task_id):
            self._messages.rows[message.id] = replace(message, read_at=datetime.now(UTC))
        return True

    def due(self, now: datetime) -> list[Task]:
        return [task for task in self.rows.values() if task.enabled and task.next_due <= now]

    def ask(self, task: Task, now: datetime, next_due: datetime, context: str) -> bool:
        self.rows[task.id] = replace(task, next_due=next_due, last_asked=now)
        if any(message.open for message in self._asked(task.id)):
            return False
        made: Message = self._messages.ask(task.username, task.question, context, tz=task.schedule.tz)
        self._messages.rows[made.id] = replace(made, source="task", task_id=task.id)
        return True


class MemoryFindingStore:
    """A ``FindingStore`` in a dictionary."""

    def __init__(self) -> None:
        self.rows: dict[int, Finding] = {}

    def add(self, kind: FindingKind, job_id: int, other_id: int, summary: str, evidence: Sequence[str]) -> bool:
        if any(f.kind == kind and {f.job_id, f.other_id} == {job_id, other_id} for f in self.rows.values()):
            return False
        new: int = len(self.rows) + 1
        found_at = datetime.now(UTC)
        self.rows[new] = Finding(new, kind, job_id, other_id, summary, tuple(evidence), "open", "", None, found_at)
        return True

    def get(self, finding_id: int) -> Finding | None:
        return self.rows.get(finding_id)

    def listed(self) -> list[Finding]:
        return sorted(self.rows.values(), key=lambda f: (f.status != "open", -f.id))

    def decide(self, finding_id: int, status: FindingStatus, by: str) -> bool:
        if self.rows[finding_id].status != "open":
            return False
        decided = replace(self.rows[finding_id], status=status, decided_by=by, decided_at=datetime.now(UTC))
        self.rows[finding_id] = decided
        return True


class MemoryBudgetStore:
    """A ``BudgetStore`` whose test says what was spent."""

    def __init__(self, **spent: str) -> None:
        self.costs: dict[str, Spent] = {project: Spent(Decimal(usd)) for project, usd in spent.items()}
        self._caps: dict[str, Cap] = {}

    def caps(self) -> dict[str, Cap]:
        return dict(self._caps)

    def set_cap(self, project: str, monthly_usd: Decimal | None, by: str, via: BudgetVia) -> None:
        self._caps[project] = Cap(monthly_usd, by, via, datetime.now(UTC))

    def spent(self, since: datetime) -> dict[str, Spent]:
        return dict(self.costs)


class MemoryActivityStore:
    """An ``ActivityStore`` in a list."""

    def __init__(self) -> None:
        self._kept: list[Activity] = []

    def add(
        self,
        job_id: int,
        username: str,
        via: Via,
        action: Action,
        detail: Mapping[str, Any],
        planner_message: int | None = None,
    ) -> None:
        now = datetime.now(UTC)
        made = Activity(len(self._kept) + 1, job_id, now, username, via, action, dict(detail), planner_message)
        self._kept.append(made)

    def of_job(self, job_id: int) -> list[Activity]:
        return [each for each in self._kept if each.job_id == job_id]


class MemoryAuditStore:
    """An ``AuditStore`` in a list."""

    def __init__(self) -> None:
        self._kept: list[AuditEntry] = []

    def add(self, username: str, via: AuditVia, action: AuditAction, target: str, detail: Mapping[str, Any]) -> None:
        now = datetime.now(UTC)
        self._kept.append(AuditEntry(len(self._kept) + 1, now, username, via, action, target, dict(detail)))

    def newest(self, limit: int, before: int | None = None) -> list[AuditEntry]:
        return [e for e in reversed(self._kept) if before is None or e.id < before][:limit]


class MemoryUserStore:
    """``UserStore`` in a dictionary."""

    def __init__(self) -> None:
        self.users_by_name: dict[str, tuple[User, str]] = {}
        self.sessions: dict[str, tuple[int, datetime]] = {}
        self.team_rows: list[Team] = []
        self.member_rows: dict[tuple[int, int], bool] = {}
        self.account_rows: dict[tuple[int, str], str] = {}
        self.token_rows: dict[str, tuple[int, ApiToken]] = {}
        self.desk_rows: dict[int, Desk] = {}

    def count(self) -> int:
        return len(self.users_by_name)

    def create(self, username: str, name: str, password_hash: str, *, org_admin: bool = False) -> User | None:
        if username in self.users_by_name:
            return None
        user = User(len(self.users_by_name) + 1, username, name, org_admin)
        self.users_by_name[username] = (user, password_hash)
        return user

    def credentials(self, username: str) -> tuple[User, str] | None:
        return self.users_by_name.get(username)

    def add_session(self, token_hash: str, user_id: int, expires_at: datetime) -> None:
        self.sessions[token_hash] = (user_id, expires_at)

    def session_user(self, token_hash: str, now: datetime) -> User | None:
        user_id, expires_at = self.sessions.get(token_hash, (0, now))
        return next((u for u, _ in self.users_by_name.values() if u.id == user_id and expires_at > now), None)

    def drop_session(self, token_hash: str) -> None:
        self.sessions.pop(token_hash, None)

    def end_sessions(self, user_id: int, keep: str | None = None) -> None:
        self.sessions = {k: v for k, v in self.sessions.items() if v[0] != user_id or k == keep}

    def add_token(self, user_id: int, name: str, token_hash: str, expires_at: datetime | None) -> ApiToken:
        token = ApiToken(len(self.token_rows) + 1, name, datetime.now(UTC), expires_at=expires_at)
        self.token_rows[token_hash] = (user_id, token)
        return token

    def tokens(self, user_id: int) -> list[ApiToken]:
        return [token for owner, token in self.token_rows.values() if owner == user_id]

    def drop_token(self, user_id: int, token_id: int) -> bool:
        found = [k for k, (owner, token) in self.token_rows.items() if (owner, token.id) == (user_id, token_id)]
        for key in found:
            del self.token_rows[key]
        return bool(found)

    def token_user(self, token_hash: str, now: datetime) -> User | None:
        owner, token = self.token_rows.get(token_hash, (0, None))
        if token is None or (token.expires_at is not None and token.expires_at <= now):
            return None
        return next((u for u, _ in self.users_by_name.values() if u.id == owner and u.active), None)

    def users(self) -> list[User]:
        return sorted((u for u, _ in self.users_by_name.values()), key=lambda u: u.username)

    def update_user(self, user: User) -> None:
        self.users_by_name[user.username] = (user, self.users_by_name[user.username][1])

    def set_password(self, user_id: int, password_hash: str) -> None:
        user = next(u for u in self.users() if u.id == user_id)
        self.users_by_name[user.username] = (user, password_hash)

    def teams(self) -> list[Team]:
        return sorted(self.team_rows, key=lambda t: t.slug)

    def create_team(self, slug: str, name: str) -> Team | None:
        if any(t.slug == slug for t in self.team_rows):
            return None
        self.team_rows.append(Team(len(self.team_rows) + 1, slug, name))
        return self.team_rows[-1]

    def describe_team(self, team_id: int, does: str) -> None:
        self.team_rows = [replace(t, does=does) if t.id == team_id else t for t in self.team_rows]

    def delete_team(self, team_id: int) -> None:
        self.team_rows = [t for t in self.team_rows if t.id != team_id]

    def members(self, team_id: int) -> list[Member]:
        return [Member(u, self.member_rows[team_id, u.id]) for u in self.users() if (team_id, u.id) in self.member_rows]

    def memberships(self, user_id: int) -> dict[str, bool]:
        rows = self.member_rows
        return {t.slug: rows[t.id, user_id] for t in self.teams() if (t.id, user_id) in rows}

    def set_member(self, team_id: int, user_id: int, *, admin: bool) -> None:
        self.member_rows[team_id, user_id] = admin

    def remove_member(self, team_id: int, user_id: int) -> None:
        self.member_rows.pop((team_id, user_id), None)

    def desks(self) -> list[Desk]:
        return sorted(self.desk_rows.values(), key=lambda d: d.name)

    def create_desk(self, desk: Desk) -> Desk | None:
        if any(d.name == desk.name for d in self.desk_rows.values()):
            return None
        made = replace(desk, id=max(self.desk_rows, default=0) + 1)
        self.desk_rows[made.id] = made
        return made

    def update_desk(self, desk: Desk) -> bool:
        if any(d.name == desk.name and d.id != desk.id for d in self.desk_rows.values()):
            return False
        self.desk_rows[desk.id] = desk
        return True

    def delete_desk(self, desk_id: int) -> None:
        self.desk_rows.pop(desk_id, None)

    def desk_projects(self, user_id: int) -> set[str]:
        username = next(u.username for u, _ in self.users_by_name.values() if u.id == user_id)
        teams = set(self.memberships(user_id))
        return {p for d in self.desk_rows.values() if username in d.users or teams & set(d.teams) for p in d.projects}

    def accounts(self, user_id: int) -> dict[str, str]:
        return {provider: account for (owner, provider), account in self.account_rows.items() if owner == user_id}

    def account_user(self, provider: str, account: str) -> User | None:
        owner = next((o for (o, p), a in self.account_rows.items() if (p, a) == (provider, account)), None)
        return next((u for u, _ in self.users_by_name.values() if u.id == owner and u.active), None)

    def set_account(self, user_id: int, provider: str, account: str) -> bool:
        if not account:
            self.account_rows.pop((user_id, provider), None)
            return True
        if any(a == account and p == provider and o != user_id for (o, p), a in self.account_rows.items()):
            return False
        self.account_rows[user_id, provider] = account
        return True
