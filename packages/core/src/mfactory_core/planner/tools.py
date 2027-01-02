"""The tools the planner is given for one message: plain functions, which it calls as the person who asked.

The reading ones are ``FactoryReads``' own. The changing ones go through ``JobActions``, as the page's routes do, so
the planner may do what its asker may do on the page and nothing more, and every change is logged. Text the planner
reads can try to steer it, so one message makes at most ``MAX_CHANGES`` changes, and the home's policies may refuse any
tool.
"""

import functools
import json
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final

from mfactory_core.budgets import ORGANIZATION
from mfactory_core.errors import FactoryError
from mfactory_core.jobs import Effort, Job, JobActions, JobService, Priority
from mfactory_core.planner.findings import FindingKind, Findings
from mfactory_core.planner.messages import PlannerError
from mfactory_core.planner.tasks import WEEKDAYS, Every, Schedule, SeenTask, Tasks, task_row
from mfactory_core.reads import FactoryReads, quoted

AGENT: Final = "planner"
"""The agent that answers in the chat, and that compares the open jobs."""
MAX_CHANGES: Final = 5
"""The most changes one message makes. The next message may make more."""
MAX_FOUND: Final = 10
"""The most findings one scan reports."""
READ_TOOLS: Final = (
    "list_projects",
    "list_pipes",
    "show_pipe",
    "read_project_file",
    "list_jobs",
    "job_status",
    "job_log",
    "read_job_file",
    "list_runs",
    "read_run",
    "list_desks",
    "list_connections",
    "list_policies",
    "list_findings",
    "list_budgets",
)
"""Methods of ``FactoryReads``."""
SCAN_READ_TOOLS: Final = ("job_status", "read_job_file")
"""What a scan may read: it sees every job, so it is given no more than it needs."""
CHANGE_TOOLS: Final = (
    "create_job",
    "assign_job",
    "set_priority",
    "set_effort",
    "make_job_wait",
    "continue_job",
    "open_sub_job",
    "report_outcome",
    "run_pipe",
    "stop_job",
    "set_budget",
    "remove_budget",
)
"""Methods of ``PlannerTools``."""
SCHEDULE_TOOLS: Final = ("schedule_question", "change_scheduled_question", "delete_scheduled_question")
"""Methods of ``PlannerTools`` that change the person's own scheduled questions, and no job."""
TOOLS: Final[Mapping[str, bool]] = (
    dict.fromkeys((*READ_TOOLS, "who_can_hold", "list_scheduled_questions", "report_finding"), False)
    | dict.fromkeys((*CHANGE_TOOLS, *SCHEDULE_TOOLS), True)
)
"""Every tool the planner is ever given, and whether it changes something. ``report_finding`` is a scan's, and only
suggests."""


@dataclass(frozen=True, slots=True)
class Target:
    """What a tool call is about, for the policies. Empty for a call that only reads."""

    project: str = ""
    pipe: str = ""
    assignee: str = ""
    """Who holds the job, as the job writes it."""


type ToolCheck = Callable[[str, bool, Target], str]
"""Asked before a call: the tool, whether it changes something, and its target. Why it is refused, or ""."""


type Capping = Callable[[str, Decimal | None], None]
"""Sets the monthly cap of a project, or of ``ORGANIZATION``, as the person who asks. None removes it."""
EVERY_PROJECT: Final = "*"
"""What a tool calls the whole organization. No project can have that name."""


class PlannerTools:
    """One message's tools. Make a new one for each: it counts the message's changes."""

    def __init__(
        self,
        reads: FactoryReads,
        actions: JobActions,
        jobs: JobService,
        tasks: Tasks,
        username: str,
        tz: str = "",
        check: ToolCheck = lambda *_: "",
        cap: Capping | None = None,
    ) -> None:
        """``username`` is who asks, whose scheduled questions these are, and ``tz`` their time zone. ``cap`` sets a
        budget as them."""
        self._reads = reads
        self._actions = actions
        self._jobs = jobs
        self._tasks = tasks
        self._username = username
        self._tz = tz
        self._check = check
        self._cap = cap
        self._made = 0
        self._lock = threading.Lock()  # a model may ask for several calls at once, and they run on threads

    def all(self) -> list[Callable[..., str]]:
        """What a person in the chat gets."""
        changing = [_as_tool(getattr(self, name)) for name in (*CHANGE_TOOLS, *SCHEDULE_TOOLS)]
        return [*self.reading(), _as_tool(self.who_can_hold), _as_tool(self.list_scheduled_questions), *changing]

    def reading(self) -> list[Callable[..., str]]:
        """What a question gets that is asked with nobody there: nothing that changes anything."""
        return [_as_tool(_looking(getattr(self._reads, name), self._check)) for name in READ_TOOLS]

    def who_can_hold(self, job_id: int | str) -> dict[str, Any]:
        """The users and teams a job may be assigned to or wait for, by name and by the id the other tools take."""
        _allow(self._check, "who_can_hold", False, Target())
        job: Job = self._reads.job(job_id)
        return {
            "users": [{"username": user.username, "name": user.name} for user in self._actions.assignable(job)],
            "teams": [{"team": team.slug, "name": team.name} for team in self._actions.teams()],
        }

    def list_scheduled_questions(self) -> list[dict[str, Any]]:
        """The person's own scheduled questions, which you answer each hour, day or week: when each is asked, and what
        you answered last."""
        _allow(self._check, "list_scheduled_questions", False, Target())
        return [task_row(seen) for seen in self._tasks.of(self._username)]

    # ---- the changes ----

    def schedule_question(
        self, question: str, every: Every, at: str = "09:00", weekday: str = "Monday", time_zone: str = ""
    ) -> dict[str, Any]:
        """Ask yourself a question for the person ``every`` hour, day or week. They find the answer on their home page.

        Write ``question`` so that it stands on its own, as they would ask it then. You can only read when you answer
        it, so it cannot be about a change. ``at`` is the time as ``HH:MM`` (of an hour only the minutes count), and
        ``weekday`` is for ``week``. ``time_zone``, such as ``Europe/Paris``, is theirs when not given. Each answer
        spends model tokens."""
        schedule = Schedule(every, at, _weekday(weekday), time_zone or self._tz or "UTC")
        with self._change("schedule_question", Target()):
            return task_row(SeenTask(self._tasks.add(self._username, question, schedule), None))

    def change_scheduled_question(
        self,
        question_id: int,
        question: str = "",
        every: Every | None = None,
        at: str = "",
        weekday: str = "",
        time_zone: str = "",
        paused: bool | None = None,
    ) -> dict[str, Any]:
        """Change one of the person's scheduled questions, by the id ``list_scheduled_questions`` gives: its words, when
        it is asked, or both. What you leave out stays. ``paused`` true stops it until it is set to false."""
        found: SeenTask | None = next((s for s in self._tasks.of(self._username) if s.task.id == question_id), None)
        if found is None:
            raise PlannerError(f"there is no scheduled question {question_id}")
        now: Schedule = found.task.schedule
        schedule = Schedule(
            every or now.every,
            at or now.at,
            _weekday(weekday) if weekday else now.weekday,
            time_zone or now.tz,
        )
        with self._change("change_scheduled_question", Target()):
            on: bool | None = None if paused is None else not paused
            return task_row(
                self._tasks.change(self._username, question_id, question=question or None, schedule=schedule, on=on)
            )

    def delete_scheduled_question(self, question_id: int) -> str:
        """Delete one of the person's scheduled questions, by the id ``list_scheduled_questions`` gives."""
        with self._change("delete_scheduled_question", Target()):
            return f"deleted: {self._tasks.delete(self._username, question_id).question}"

    def create_job(
        self, project: str, title: str, text: str = "", pipe: str | None = None, effort: Effort = "default"
    ) -> dict[str, Any]:
        """Start a job in a project. Its agents start on their own and spend model tokens.

        ``title`` and ``text`` say what to do; the job's first step reads them. ``pipe`` is one of the project's pipes,
        its default one when not given. ``effort`` is as in ``set_effort``. Each call makes a new job, so do not repeat
        one that worked.
        """
        row: dict[str, Any] = self._reads.project(project)
        name: str = str(row["name"])
        with self._change("create_job", Target(name, pipe or self._default_pipe(name))):
            return self._jobs.summary(self._actions.create(name, pipe, title, text, effort=effort))

    def assign_job(self, job_id: int | str, username: str = "", team: str = "") -> dict[str, Any]:
        """Assign a job to a user or a team, in place of who has it. With neither it is assigned to nobody."""
        job: Job = self._reads.job(job_id)
        with self._change("assign_job", _of(job)):
            return self._jobs.summary(self._actions.assign(job.id, username, team))

    def set_priority(self, job_id: int | str, priority: Priority) -> dict[str, Any]:
        """Say how urgent a job is: ``urgent``, ``high``, ``normal`` or ``low``. Workers take the most urgent job first,
        and people see it first. Its sub jobs keep theirs."""
        job: Job = self._reads.job(job_id)
        with self._change("set_priority", _of(job)):
            return self._jobs.summary(self._actions.prioritize(job.id, priority))

    def set_effort(self, job_id: int | str, effort: Effort) -> dict[str, Any]:
        """Say how hard a job's agents think: ``low``, ``medium``, ``high``, or ``default`` for each model's own. Lower
        mostly costs less, and may do worse on hard work. It counts from the job's next agent run, and its sub jobs keep
        theirs. A model that takes no effort runs as before."""
        job: Job = self._reads.job(job_id)
        with self._change("set_effort", _of(job)):
            return self._jobs.summary(self._actions.set_effort(job.id, effort))

    def make_job_wait(
        self,
        job_id: int | str,
        username: str = "",
        team: str = "",
        other_job: int | str | None = None,
        reason: str = "",
    ) -> dict[str, Any]:
        """Pause a job until a user or a team has done something, or until another job is done. Name one of the three.
        A ``reason`` is needed for a user or a team. A wait for a job ends by itself when that job is done."""
        job: Job = self._reads.job(job_id)
        other: int | None = None if other_job is None else self._reads.job(other_job).id
        with self._change("make_job_wait", _of(job)):
            paused: Job = self._actions.wait(job.id, username=username, team=team, job=other, reason=reason)
            return self._jobs.summary(paused)

    def continue_job(self, job_id: int | str, text: str = "") -> dict[str, Any]:
        """End a job's wait, so that it goes on. ``text`` is a note its later steps read."""
        job: Job = self._reads.job(job_id)
        with self._change("continue_job", _of(job)):
            return self._jobs.summary(self._actions.resume(job.id, text))

    def open_sub_job(
        self,
        job_id: int | str,
        title: str,
        text: str = "",
        pipe: str | None = None,
        username: str = "",
        team: str = "",
    ) -> dict[str, Any]:
        """Open a job that ``job_id`` then waits for, in the same project. Gives the new job. Without a ``pipe`` a
        person answers it once and no agent runs; ``username`` or ``team`` is who. With a ``pipe`` its agents do it. It
        starts with the priority and the effort of ``job_id``."""
        job: Job = self._reads.job(job_id)
        with self._change("open_sub_job", Target(job.project, pipe or job.pipe, job.assignee)):
            return self._jobs.summary(self._actions.open_sub_job(job.id, pipe, title, text, username, team))

    def report_outcome(self, job_id: int | str, step: str, outcome: str, text: str = "") -> dict[str, Any]:
        """Answer a job's step, such as an approval, with one of the outcomes ``job_status`` lists, and move the job on.
        It counts as the answer of the person you talk to. ``step`` must still be the job's step. ``text`` is what
        they want to say with it, which later steps read. Sub jobs that an agent proposed are opened as proposed."""
        job: Job = self._reads.job(job_id)
        with self._change("report_outcome", _of(job)):
            return self._jobs.summary(self._actions.report(job.id, step, outcome, text))

    def run_pipe(self, job_id: int | str, pipe: str | None = None) -> dict[str, Any]:
        """Let agents do a sub job that waits for a person's one answer. ``pipe`` is one of its project's pipes, the
        default one when not given. The agents spend model tokens."""
        job: Job = self._reads.job(job_id)
        with self._change("run_pipe", Target(job.project, pipe or self._default_pipe(job.project), job.assignee)):
            return self._jobs.summary(self._actions.run_pipe(job.id, pipe))

    def stop_job(
        self, job_id: int | str, reason: str = "", duplicate_of: int | str | None = None
    ) -> dict[str, Any]:
        """End a job as rejected, at whatever step it is. It cannot be started again. It needs a ``reason``, or the job
        it duplicates. Its issue gets a comment with the reason."""
        job: Job = self._reads.job(job_id)
        other: int | None = None if duplicate_of is None else self._reads.job(duplicate_of).id
        with self._change("stop_job", _of(job)):
            return self._jobs.summary(self._actions.stop(job.id, reason, other))

    def set_budget(self, project: str, monthly_usd: float) -> dict[str, Any]:
        """Set the most dollars a month that may be spent on models, in place of the cap there is. ``project`` is a
        project's name, or ``*`` for the whole organization. Once it is reached no agent starts, and jobs wait until it
        is raised or the next month begins. Only an admin of the organization may. Gives the budgets as they are then.
        """
        return self._capped("set_budget", project, Decimal(str(monthly_usd)))

    def remove_budget(self, project: str) -> dict[str, Any]:
        """Take the monthly cap off a project, or off the whole organization with ``*``, so that nothing limits what is
        spent. Only an admin of the organization may."""
        return self._capped("remove_budget", project, None)

    # ---- shared ----

    def _capped(self, tool: str, project: str, monthly_usd: Decimal | None) -> dict[str, Any]:
        if self._cap is None:
            raise PlannerError("there are no budgets")
        if not project.strip():  # never taken for the organization's
            raise PlannerError("name a project, or * for the whole organization")
        name: str = ORGANIZATION if project == EVERY_PROJECT else project
        with self._change(tool, Target(name)):
            self._cap(name, monthly_usd)
        return self._reads.list_budgets()

    def _default_pipe(self, project: str) -> str:
        pipes: dict[str, Any] = self._reads.project(project).get("pipelines") or {}
        return str(pipes.get("default") or "")

    @contextmanager
    def _change(self, tool: str, target: Target) -> Iterator[None]:
        """Around one change: allowed by the policies, and within the number a message may make. One that fails does not
        count."""
        with self._lock:
            if self._made >= MAX_CHANGES:
                raise PlannerError(
                    f"one message makes at most {MAX_CHANGES} changes, and this one has. Say what is left to do: "
                    "the person can ask for it in their next message"
                )
            _allow(self._check, tool, True, target)
            yield
            self._made += 1


class ScanTools:
    """One scan's tools. It acts for nobody and sees every job, so it can change none: it reads jobs, and reports."""

    def __init__(
        self,
        reads: FactoryReads,
        findings: Findings,
        check: ToolCheck = lambda *_: "",
        redact: Callable[[str], str] = str,
    ) -> None:
        self._reads = reads
        self._findings = findings
        self._check = check
        self._redact = redact
        self._found = 0
        self._lock = threading.Lock()

    def all(self) -> list[Callable[..., str]]:
        looking = [_looking(getattr(self._reads, name), self._check) for name in SCAN_READ_TOOLS]
        return [_as_tool(tool) for tool in (*looking, self.report_finding)]

    def report_finding(
        self, kind: FindingKind, job_id: int | str, other_job: int | str, summary: str, evidence: Sequence[str] = ()
    ) -> str:
        """Report that ``job_id`` is a ``duplicate`` of ``other_job``, or ``depends`` on it. ``summary`` is one sentence
        that says why. ``evidence`` is up to five short lines that show it, each naming the job and where it says so."""
        with self._lock:
            if self._found >= MAX_FOUND:
                raise PlannerError(f"one scan reports at most {MAX_FOUND} findings: report the surest first next time")
            _allow(self._check, "report_finding", False, Target())
            job, other = self._reads.job(job_id), self._reads.job(other_job)
            lines: list[str] = [self._redact(line) for line in evidence]
            self._findings.report(kind, job.id, other.id, self._redact(summary), lines)
            self._found += 1
        return f"reported: {job.key}, {other.key}"


def _weekday(name: str) -> int:
    found: int | None = next((n for n, day in enumerate(WEEKDAYS) if day.lower() == name.strip().lower()), None)
    if found is None:
        raise PlannerError(f'"{name}" is no weekday. They are: {", ".join(WEEKDAYS)}')
    return found


def _allow(check: ToolCheck, tool: str, change: bool, target: Target) -> None:
    refusal: str = check(tool, change, target)
    if refusal:
        raise PlannerError(refusal)


def _looking(read: Callable[..., Any], check: ToolCheck) -> Callable[..., Any]:
    @functools.wraps(read)
    def tool(*args: Any, **kwargs: Any) -> Any:
        _allow(check, read.__name__, False, Target())
        return read(*args, **kwargs)

    return tool


def _of(job: Job) -> Target:
    return Target(job.project, job.pipe, job.assignee)


def _as_tool(function: Callable[..., Any]) -> Callable[..., str]:
    """``function`` as a model calls it. What it gives is fenced whole as data, since titles, reasons and file names in
    it were written by others too. What it refuses is told to the model, which a raised error would stop."""

    @functools.wraps(function)
    def tool(*args: Any, **kwargs: Any) -> str:
        try:
            found: Any = function(*args, **kwargs)
        except FactoryError as e:
            return f"Error: {e}"
        text: str = found if isinstance(found, str) else json.dumps(found, ensure_ascii=False, default=str)
        return quoted(f"What {function.__name__} gave", text)

    return tool
