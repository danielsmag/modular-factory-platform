"""A job as the platform holds it: one run of a pipe, where it is, and how it got there.

A job keeps the pipe it started with (``pipe_declaration`` and ``pipe_digest``), so editing the pipe never
changes a job already running. The database row is the only record of a job: nothing keeps one in memory.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Literal

from mfactory_core.errors import FactoryError
from mfactory_core.usage import TokenUsage

type JobStatus = Literal["running", "waiting", "done", "rejected", "failed"]
"""``running``: at a step a worker or a person reports on. ``waiting``: at a human step. The rest are end states."""

type IssueSource = Literal["github", "jira"]
"""The tracker a job's issue or ticket is in."""

type Priority = Literal["urgent", "high", "normal", "low"]
"""How urgent a job is: the order in which workers take jobs and people see them."""
PRIORITIES: Final[tuple[Priority, ...]] = ("urgent", "high", "normal", "low")
"""The most urgent first."""

type Effort = Literal["default", "low", "medium", "high"]
"""How hard a job's agents think, and so what they spend. ``default`` leaves it to each model."""
EFFORTS: Final[tuple[Effort, ...]] = ("default", "low", "medium", "high")

JOB_HOLDER: Final = "job:"
"""``waiting_for`` of a job that waits for another job: this and that job's id. No username has a colon."""

SUB_JOBS: Final = "jobs:"
"""``waiting_for`` of a job that waits for its own sub jobs: those with ``holds_parent``."""
JOBS_STEP: Final = "jobs"
"""The type of a step that opens sub jobs. A worker does it, with no agent."""


RETRY_NOTE: Final = ". Trying again"
"""The end of the ``note`` of a job whose failed step the worker runs again by itself."""
REMOTE_NOTE: Final = "waiting for the remote agent "
"""What a job's ``note`` starts with while an agent that runs elsewhere works on its step: the job is not stuck."""
CI_NOTE: Final = "waiting for CI: "
"""What a job's ``note`` starts with while the repository's CI works on its commit: the job is not stuck."""

JOB_KEY_PREFIX: Final = "MF-"
"""What every job's key starts with. The web app's ``job-route.ts`` reads it too."""


def job_key(job_id: int) -> str:
    """A job as people name it, ``MF-57``: unique across the platform."""
    return f"{JOB_KEY_PREFIX}{job_id}"


def job_id_of(text: str) -> int | None:
    """The id in a key (``MF-57``, in any case) or in a bare id (``57``), None when ``text`` is neither."""
    digits: str = text.strip().upper().removeprefix(JOB_KEY_PREFIX)
    return int(digits) if digits.isascii() and digits.isdigit() else None


def job_holder(job_id: int) -> str:
    return f"{JOB_HOLDER}{job_id}"


def waited_job(holder: str) -> int | None:
    """The id of the job ``holder`` names, None when it names a user, a team or nobody."""
    return int(holder.removeprefix(JOB_HOLDER)) if holder.startswith(JOB_HOLDER) else None


OPEN_STATUSES: Final[frozenset[str]] = frozenset({"running", "waiting"})
STOP: Final = "STOP"
"""The outcome in the history of a job a person stopped. No step takes it: ``engine.stop`` writes it."""
DECISIONS: Final[tuple[str, ...]] = ("APPROVE", "REJECT", STOP)
"""The outcomes by which a person approves or turns down what a job made, or stops the job."""
_PEOPLE: Final[tuple[str, ...]] = ("user:", "github:", "jira:")
"""What ``HistoryEntry.by`` starts with when the platform knows a person moved the job."""
END_STEP_TYPE: Final = "end"
"""The ``step_type`` of a finished job: its ``step`` is the end state it reached."""


class JobError(FactoryError):
    """A job cannot be created, moved or found."""


class JobNotFoundError(JobError):
    """No job has the id asked for."""


class JobNotAllowedError(JobError):
    """Who asks sees the job, but may not change it so."""


class OutcomeError(JobError):
    """The outcome is not one the job's step takes, or the job has finished."""


class JobPausedError(JobError):
    """The job waits for someone: nothing answers its step until it goes on."""


class JobConflictError(JobError):
    """Someone else moved the job since it was read: read it again."""


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    """One move of a job: the step it left, the outcome, and the step that outcome led to."""

    step: str
    outcome: str | None
    """None when the job was escalated without an outcome, such as after an agent failed three times."""
    to: str
    at: datetime
    reason: str = ""
    by: str | None = None
    """Who reported the outcome, as they gave it. Not checked: there is no login yet."""
    skipped: bool = False
    """The step is switched off, so the job passed through it by its ``skip`` edge."""
    usage: TokenUsage | None = None
    """The tokens the step's agent used, when an agent ended the step."""
    by_name: str = ""
    """The name to show for ``by``, when ``by`` is an id nobody reads (``jira:5b10a``). Empty: show ``by``."""

    @property
    def is_decision(self) -> bool:
        """A person approved, rejected or stopped the job."""
        return self.outcome in DECISIONS and (self.by or "").startswith(_PEOPLE)


@dataclass(frozen=True, slots=True)
class IssueRef:
    """The GitHub issue or Jira ticket a job came from. The job keeps a copy of its text; this is the link back."""

    key: str
    """How its tracker names it: ``12`` on GitHub, ``ABC-12`` in Jira."""
    url: str
    author: str
    """Who opened it, as the tracker identifies them: a GitHub login, or a Jira account id (empty: Jira hides it)."""
    source: IssueSource = "github"
    author_name: str = ""
    """The name to show for ``author``. Empty: ``author`` is itself the name."""

    @property
    def number(self) -> int | None:
        """The GitHub issue's number. None for a Jira ticket."""
        return int(self.key) if self.source == "github" else None


@dataclass(frozen=True, slots=True)
class Ticket:
    """An open issue or ticket, as its tracker gave it. Its text is written by anyone who can open one: it is data."""

    ref: IssueRef
    title: str
    text: str


@dataclass(frozen=True, slots=True)
class Job:
    id: int
    """0 until the store saves the job for the first time."""
    project: str
    pipe: str
    pipe_digest: str
    pipe_declaration: Mapping[str, Any]
    """The pipe as it was when the job started, ``extends`` merged: ``Pipeline.to_declaration()``."""
    title: str
    text: str
    status: JobStatus
    step: str
    step_type: str
    """The current step's type (``agent``, ``human`` …), or ``end`` once the job has finished."""
    created_at: datetime
    taken: Mapping[str, int] = field(default_factory=dict)
    """How many times in a row each ``step.OUTCOME`` was taken: what ``max`` on an edge counts."""
    history: tuple[HistoryEntry, ...] = ()
    attempts: int = 0
    """How many times a worker has tried the current step."""
    note: str = ""
    """Why the job is not moving, such as a step no agent can run. Cleared by the next move."""
    version: int = 0
    """Goes up with every move. A save names the version it read and fails if another save came first."""
    finished_at: datetime | None = None
    number: int = 0
    """The job's place in its project, as ``hello-world #3``. 0 until the store saves the job for the first time."""
    issue: IssueRef | None = None
    """The issue or ticket the job was made from. None for a job made by hand."""
    branch: str | None = None
    """The branch the job's builds commit to, ``factory/MF-<id>``. None until the first build commits."""
    head_sha: str | None = None
    """The commit at the tip of ``branch`` as the platform last left it: what the checks and the merge are pinned to."""
    pr_number: int | None = None
    pr_url: str | None = None
    """The pull request the first build opened for ``branch``. None before it, and when the step says ``pr: none``."""
    issue_note: str = ""
    """Why the job's Jira ticket did not move with it. Not in ``note``: the job itself goes on."""
    assignee: str = ""
    """Who the job is assigned to: a username, ``team:<slug>``, or "" for nobody. Set by ``JobStore.assign``,
    never by a move."""
    waiting_for: str = ""
    """Who the job waits for, written as ``assignee`` is, or ``job:<id>`` for another job, ``SUB_JOBS`` for its own, ""
    for nobody. While it is set no worker claims the job and no answer moves it. Set by ``JobStore.wait`` and
    ``JobStore.create_sub_job``, and cleared by ``JobStore.resume``, the job's end, or the end in ``done`` of what it
    waits for."""
    waiting_reason: str = ""
    waiting_by: str = ""
    """The username of who made it wait."""
    waiting_since: datetime | None = None
    parent_id: int | None = None
    """The job this one is a sub job of, in the same project. A sub job has none of its own."""
    holds_parent: bool = False
    """The parent's present wait is for this job too. Never changed by its own moves."""
    parent_version: int | None = None
    """The parent's ``version`` at the ``jobs`` step that opened this one. None when a person opened it."""
    priority: Priority = "normal"
    """Set when the job is made and by ``JobStore.prioritize``, never by a move. A sub job starts with its parent's."""
    effort: Effort = "default"
    """Set as ``priority`` is, by ``JobStore.set_effort``. The next run of an agent uses it."""
    private_text: bool = False
    """An agent of this job read other systems and the repository is public, so what the agents write is not put on
    GitHub. Set by ``JobStore.keep_text_private``, never cleared."""
    working: bool = False
    """True while a worker holds the job: its claim has not run out. Read from the store, never saved."""

    @property
    def key(self) -> str:
        return job_key(self.id)

    @property
    def open(self) -> bool:
        return self.status in OPEN_STATUSES

    @property
    def decisions(self) -> tuple[HistoryEntry, ...]:
        """Every approval and rejection a person gave, the oldest first."""
        return tuple(entry for entry in self.history if entry.is_decision)

    @property
    def failure(self) -> str:
        """Why the work on its step failed, "" when it did not. Such a job is seldom ``failed``: it is ``running`` while
        a worker tries again, and then ``waiting`` for the person it was escalated to."""
        if self.status == "running":
            return self.note if self.note.endswith(RETRY_NOTE) else ""
        last: HistoryEntry | None = self.history[-1] if self.history else None
        if last is None or not (self.status == "failed" or (self.status == "waiting" and last.outcome is None)):
            return ""
        return last.reason


@dataclass(frozen=True, slots=True)
class JobFile:
    """A step's text: an agent's answer, or what a person wrote with an outcome. Named ``<step>.md``."""

    name: str
    step: str
    body: str
    at: datetime


@dataclass(frozen=True, slots=True)
class Outgoing:
    """A comment waiting to be written on a job's issue or ticket: the outbox of ``JobStore``."""

    id: int
    job_id: int
    version: int
    """The job's version when the comment was made: one comment per move."""
    kind: str
    """``ask`` (the job waits at a human step), or the end status: ``done``, ``rejected``, ``failed``."""
    body: str
    """The text, without the link and the marker: ``comments.render`` adds them when it is written."""
    token: str
    """Made up when the row is, and known only to the platform: it makes the marker one nobody else can write."""
    project: str
    issue_source: IssueSource
    issue_key: str
    """The issue it goes on, as ``IssueRef`` names it."""
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Asked:
    """The comment that asked a job's question on its issue, once it is written there."""

    comment_id: int | None
    """The tracker's id for it. On GitHub, every comment written on the issue after it has a larger id. None when it
    was written before the ids were kept."""
    at: datetime
    """When the comment was made ready. Nothing written on the issue before that can be a reply to it."""
