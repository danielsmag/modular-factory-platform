"""The scheduler's loop: each project's labelled issues become jobs, once, and the jobs' comments are written.

It only reads and writes the trackers and calls ``JobService``: a job is made by ``create_from_issue``, so the
engine's rules apply as they do to a job made by hand. An issue gives one job, ever: the store refuses a second job
for the same issue, so a second poll, a second copy of the scheduler, or a label taken off and put on again makes
nothing. The labelled tickets of any Jira project become jobs too, each in the project it is for (``routing.py``).
With ``[issues] authors``, only some authors' issues do (``authors.py``).
A project that cannot be read (not found, rate limit, its pipe broken) is logged and skipped; the others go on.

A job from an issue that waits for a person, or ends, owes its issue a comment. The store keeps it in the outbox with
the move that made it; the scheduler writes the outbox oldest first, once. A comment carries a hidden marker, and the
scheduler looks for it on the issue before writing, so a crash between writing and marking it sent writes nothing
twice. A comment that fails (no permission to write, a rate limit) stays in the outbox with the reason on the job's
``note``, and the project's later comments on that tracker wait for it so an issue's comments stay in order; it is
tried again on the next tick. One the tracker will never take (the issue is gone) is given up.

A job that waits at a step for the author answers from the issue. The first comment written after the platform's
question, by the author of the issue (in Jira, the ticket's reporter), and not by the platform itself, is the answer:
the job takes ``ANSWER`` with its text, and the step's file is that text. Someone else's comment is not an answer, so
``who`` is enforced here, because the tracker knows who wrote a comment. When the author closes the GitHub issue, or
anyone moves the Jira ticket to a done status, the job takes ``REJECT`` if the step takes it.

A job that waits for a maintainer answers from the issue too: a reply after the question that starts with
``/mfactory`` says in their own words what they want. With sign-in on, the writer's account has to be linked to a user
who may answer for the project (a member of its team, or the organization's admin), and anyone else is told so once.
With sign-in off, on GitHub it has to be by someone who can push to the repository, and such a reply from anyone else
is ignored; on Jira anyone who can comment on the ticket may. A model reads which of the step's outcomes that is
(``replies.py``), the job takes it, and the words are the step's file. The scheduler answers on the issue with how it
read the reply, or with what it could not tell, in which case the job waits on. That answer names the reply it is
about in its marker, so a reply is read once.

An issue also carries one label that says where its job is: ``mfactory: `` and the job's step, or how it ended
(``mfactory: spec-approval``, ``mfactory: rejected``). The scheduler sets it on each tick and takes the one before it
off; other labels are left alone. A Jira label has no space: ``mfactory:spec-approval``. It keeps what it has set in
memory, so a restart reads each issue's labels once.

A Jira ticket also moves on its board when the platform's ``[jira.move]`` says how: each time its job enters a step
that is named there, or ends, the ticket gets that status, by a transition its workflow allows. It is done once per
move of the job, which the store remembers, so a person who drags the ticket elsewhere is not undone. A ticket that
Jira will not move stays, with the reason on the job's ``issue_note``, and the job goes on.

A job with a pull request follows it. Closed without merging, it ends the job. Merged by a person, it is reported as
``MERGED`` at the first step that takes it, which every person's step does.

The scheduler also keeps the trace tidy: on start and then once a day it removes the events of the runs that ended
more than ``[trace] keep_days`` ago (the run itself stays, with its tokens and cost). It is the one copy that holds
the lock, so it is the one that does it. For the same reason it asks for the planner's scans of the open jobs, when one
is due (``mfactory_core.planner.scans``). A worker does them.
"""

import logging
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Final, Protocol

from mfactory_core.errors import FactoryError
from mfactory_core.github import GitHubIssues, GitHubPullState
from mfactory_core.home import JiraSettings
from mfactory_core.jira import JiraError, JiraTicket, JiraTickets
from mfactory_core.jobs import (
    Asked,
    HistoryEntry,
    IssueSource,
    Job,
    JobConflictError,
    JobService,
    Outgoing,
    Ticket,
    TraceStore,
    outcomes,
)
from mfactory_core.jobs.comments import (
    TRACKERS,
    addressed,
    answered_by,
    choices,
    is_ours,
    outcome_named,
    reply_to,
    waits_for_author,
    waits_for_maintainer,
    was_read,
)
from mfactory_core.jobs.engine import MERGED_BY_HAND
from mfactory_core.jobs.model import job_key
from mfactory_core.pipes.graph import END_STATES
from mfactory_core.planner import Scans, Tasks
from mfactory_core.projects import ProjectSet, Subscription
from mfactory_core.users import Access, People
from mfactory_scheduler.authors import AuthorGate
from mfactory_scheduler.lock import AdvisoryLock
from mfactory_scheduler.replies import Reading, ReplyReader
from mfactory_scheduler.routing import TicketRouter
from mfactory_scheduler.sources import (
    APPROVED_PREFIX,
    REJECTED_PREFIX,
    TEAM_PREFIX,
    CommentRefusedError,
    Dropped,
    GitHubSource,
    JiraSource,
    Reply,
    TicketSource,
    ticket_of,
)

log = logging.getLogger("mfactory.scheduler")

MAX_MENTIONS: Final = 10
"""The most people one question notifies."""
PRUNE_SECONDS: Final = 24 * 60 * 60
"""How often the trace is pruned."""


class SchedulerGitHub(GitHubIssues, GitHubPullState, Protocol):
    """Everything the scheduler reads and writes on GitHub: issues and their comments, and a job's pull request."""


class Scheduler:
    def __init__(
        self,
        projects: Callable[[], ProjectSet],
        github: SchedulerGitHub,
        jobs: JobService,
        reader: ReplyReader,
        label: str,
        public_url: str = "",
        traces: TraceStore | None = None,
        keep_days: int = 30,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        monotonic: Callable[[], float] = time.monotonic,
        jira: Callable[[], JiraTickets | None] = lambda: None,
        jira_settings: JiraSettings | None = None,
        people: People | None = None,
        authors: str = "anyone",
        scans: Scans | None = None,
        tasks: Tasks | None = None,
    ) -> None:
        """``projects`` is asked on every tick, so a project added to the home is followed at once.

        ``reader`` says what a maintainer's reply means.
        ``label`` is the platform's ``[issues] label``: what an issue needs unless its project names another.
        ``public_url`` is the page's address, which a comment links to; no link while it is empty.
        ``traces`` and ``keep_days`` (``[trace] keep_days``; 0 keeps for good) say what to prune, and how old.
        ``jira`` gives the reader of Jira's tickets, or None while Jira is not connected. ``jira_settings`` is the
        platform's ``[jira]``: which of them become jobs, and where they move.
        ``people`` says which user a tracker's account is. None: sign-in is off, and the tracker says who may answer.
        ``authors`` is ``[issues] authors``: whose issues become jobs. It takes ``people``.
        ``scans`` says when the planner compares the open jobs. None: it is off.
        ``tasks`` are the questions people have it answer on a schedule. None: it is off.
        """
        self._projects = projects
        self._github = github
        self._jobs = jobs
        self._reader = reader
        self._people = people
        self._scans = scans
        self._tasks = tasks
        self._gate: AuthorGate | None = (
            AuthorGate(people, "team" if authors == "team" else "users")
            if people is not None and authors != "anyone"
            else None
        )
        jira_settings = jira_settings or JiraSettings()
        self._moves: Mapping[str, str] = jira_settings.move
        self._jira = JiraSource(jira, label, jira_settings)
        self._router = TicketRouter(self._jira)
        self._issues = GitHubSource(github, label)
        self._sources: dict[IssueSource, TicketSource] = {"github": self._issues, "jira": self._jira}
        self._public_url = public_url
        self._traces = traces
        self._keep_days = keep_days
        self._clock = clock
        self._monotonic = monotonic
        self._next_prune: float = 0.0
        self._failing: dict[str, str] = {}  # project -> the last reason it was skipped, so a repeat is not logged again
        # By tracker and the reply's id there. Replies by people who may not command: asked once, not on every tick.
        self._refused: set[tuple[IssueSource, int]] = set()
        # What to say to a reply that was not clear, until it is on the issue.
        self._unsent: dict[tuple[IssueSource, int], str] = {}
        self._unknown: set[tuple[str, str]] = set()  # by project, the names in [jira.move] its pipe lacks
        # job id -> what its issue's labels were last made from
        self._labelled: dict[int, tuple[object, ...]] = {}

    def tick(self) -> list[Job]:
        """Make the jobs that are missing, in every project that takes issues, write the comments that are due, then
        read the issues for the answers the jobs wait for.

        Returns the new jobs.
        """
        subscriptions: Mapping[str, Subscription] = self._projects().subscriptions
        created: list[Job] = []
        # The keys of each project's open labelled issues, by tracker, when they were read.
        still_open: dict[tuple[str, IssueSource], set[str]] = {}
        for subscription in subscriptions.values():
            if not subscription.issues:
                continue
            key: str = f"{subscription.name} issues"
            try:
                tickets: list[Ticket] = self._issues.tickets(subscription)
                created += self._make(subscription, self._issues, tickets)
                still_open[subscription.name, "github"] = {ticket.ref.key for ticket in tickets}
                self._failing.pop(key, None)
            except FactoryError as e:
                if self._failing.get(key) != str(e):
                    log.warning("%s: its GitHub issues are skipped: %s", subscription.name, e)
                self._failing[key] = str(e)
        created += self._route_tickets(subscriptions, still_open)
        self._write_comments(subscriptions)
        self._read_answers(subscriptions, still_open)
        self._read_pulls(subscriptions)
        # Last, so a move made above shows on this tick. Labels first: a workflow can lock a ticket that is done.
        self._label_issues(subscriptions)
        self._move_tickets(subscriptions)
        return created

    def run_forever(self, stop: threading.Event, interval: float, lock: AdvisoryLock) -> None:
        """Tick every ``interval`` seconds while this copy holds the lock, until ``stop`` is set."""
        try:
            while not stop.is_set():
                if lock.held():
                    try:
                        self.tick()
                    except FactoryError as e:  # the home's projects cannot be read, or the database is down
                        log.warning("%s", e)
                    self.prune_if_due()
                    self.scan_if_due()
                    self.ask_if_due()
                stop.wait(interval)
        finally:
            lock.release()

    def scan_if_due(self) -> None:
        """Ask the planner to compare the open jobs, when it is time and something has changed."""
        if self._scans is None:
            return
        try:
            if self._scans.add_if_due() is not None:
                log.info("asked the planner to compare the open jobs")
        except FactoryError as e:  # the database is down: tried again on the next tick
            log.warning("cannot ask for a scan of the open jobs: %s", e)

    def ask_if_due(self) -> None:
        """Ask the planner the scheduled questions whose time has come. A worker answers them."""
        if self._tasks is None:
            return
        try:
            for task in self._tasks.ask_due():
                log.info("asked the planner the scheduled question %s of %r", task.id, task.username)
        except FactoryError as e:  # the database is down: tried again on the next tick
            log.warning("cannot ask the scheduled questions: %s", e)

    def prune_if_due(self) -> None:
        """Remove the events of the runs older than ``keep_days``, on the first call and then once a day."""
        if self._traces is None or self._keep_days <= 0 or self._monotonic() < self._next_prune:
            return
        try:
            removed: int = self._traces.prune(self._clock() - timedelta(days=self._keep_days))
        except FactoryError as e:  # the database is down: tried again on the next tick
            log.warning("cannot remove old trace events: %s", e)
            return
        self._next_prune = self._monotonic() + PRUNE_SECONDS
        if removed:
            log.info("removed %d trace events of runs that ended more than %d days ago", removed, self._keep_days)

    def _make(self, subscription: Subscription, source: TicketSource, tickets: list[Ticket]) -> list[Job]:
        """The jobs of the tickets that had none, and whose author may start one."""
        made: list[Job] = []
        for ticket in tickets if self._gate is None else self._allowed(self._gate, subscription, source, tickets):
            job: Job | None = self._jobs.create_from_issue(subscription.name, None, ticket)
            if job is not None:
                log.info("%s: made from %s", job.key, ticket.ref.url)
                made.append(job)
        return made

    def _allowed(
        self, gate: AuthorGate, subscription: Subscription, source: TicketSource, tickets: list[Ticket]
    ) -> list[Ticket]:
        """The tickets without a job that ``[issues] authors`` lets become one. What is wrong with one, such as a locked
        issue that takes no comment, holds up no other."""
        have: set[str] = self._jobs.store.issued(subscription.name, source.name, [t.ref.key for t in tickets])
        allowed: list[Ticket] = []
        for ticket in tickets:
            if ticket.ref.key in have:
                continue
            key: str = f"{subscription.name} {source.name} {ticket.ref.key} author"
            try:
                if gate.allows(subscription, source, ticket):
                    allowed.append(ticket)
                self._failing.pop(key, None)
            except FactoryError as e:
                if self._failing.get(key) != str(e):
                    log.warning("%s: %s is skipped: %s", subscription.name, ticket.ref.url, e)
                self._failing[key] = str(e)
        return allowed

    def _route_tickets(
        self, subscriptions: Mapping[str, Subscription], still_open: dict[tuple[str, IssueSource], set[str]]
    ) -> list[Job]:
        """Make the jobs of the labelled tickets of any Jira project, each in the project it is for. A ticket gives one
        job in the whole platform."""
        key: str = "jira tickets"
        made: list[Job] = []
        try:
            found: list[JiraTicket] | None = self._jira.tickets() if subscriptions else None
            if found is None:
                return made
            keys: set[str] = {ticket.key for ticket in found}
            for name in subscriptions:
                still_open[name, "jira"] = keys
            have: set[str] = self._jobs.store.ticketed(list(keys))
            for ticket in found:
                if ticket.key not in have:
                    made += self._route(ticket, subscriptions)
            self._failing.pop(key, None)
        except FactoryError as e:  # Jira or the database is down: the next tick tries again
            if self._failing.get(key) != str(e):
                log.warning("Jira tickets are skipped: %s", e)
            self._failing[key] = str(e)
        return made

    def _route(self, ticket: JiraTicket, subscriptions: Mapping[str, Subscription]) -> list[Job]:
        """The ticket's job, once its project is known. What is wrong with one ticket, or one project, is logged and
        holds up no other."""
        key: str = f"jira ticket {ticket.key}"
        try:
            project: str | None = self._router.project(ticket, subscriptions)
            made: list[Job] = []
            if project is not None:
                made = self._make(subscriptions[project], self._jira, [ticket_of(ticket)])
            self._failing.pop(key, None)
            return made
        except FactoryError as e:
            if isinstance(e, JiraError) and e.status not in (400, 403, 404, 413):
                raise  # not about this ticket: Jira is down, or refuses the account
            if self._failing.get(key) != str(e):
                log.warning("%s is skipped: %s", ticket.key, e)
            self._failing[key] = str(e)
            return []

    def _label_issues(self, subscriptions: Mapping[str, Subscription]) -> None:
        for subscription in subscriptions.values():
            try:
                jobs: list[Job] = self._jobs.jobs(subscription.name, None, 500)
            except FactoryError as e:  # the database is down: the next tick tries again
                log.warning("%s: %s", subscription.name, e)
                continue
            for name, source in self._sources.items():
                key: str = f"{subscription.name} {name} labels"
                try:
                    for job in jobs:
                        status: str = job.step if job.open else job.status
                        if job.issue is None or job.issue.source != name:
                            continue
                        decided: tuple[HistoryEntry, ...] = job.decisions
                        seen: tuple[object, ...] = (status, subscription.team, *((e.outcome, e.by) for e in decided))
                        if self._labelled.get(job.id) == seen:
                            continue
                        source.show_status(subscription, job.issue.key, status, self._tags(subscription, decided))
                        self._labelled[job.id] = seen
                    self._failing.pop(key, None)
                except FactoryError as e:  # no permission, a rate limit: the next tick tries again
                    if self._failing.get(key) != str(e):
                        log.warning("%s: cannot label its %s issues: %s", subscription.name, TRACKERS[name], e)
                    self._failing[key] = str(e)

    def _move_tickets(self, subscriptions: Mapping[str, Subscription]) -> None:
        """Give the ticket of each job that moved the status ``[jira.move]`` names for the job's step, once per move."""
        for subscription in subscriptions.values():
            key: str = f"{subscription.name} jira moves"
            try:
                for job in self._jobs.store.unmoved(subscription.name):
                    assert job.issue is not None
                    if self._moves:
                        self._check_steps(job)
                    status: str | None = self._moves.get(job.step)  # a job that ended is at done, rejected or failed
                    note: str = "" if status is None else self._jira.move(job.issue.key, status)
                    self._jobs.store.ticket_moved(job, note)
                    if note:
                        log.warning("%s: %s", job.key, note)
                self._failing.pop(key, None)
            except FactoryError as e:  # Jira or the database is down: the next tick tries again
                if self._failing.get(key) != str(e):
                    log.warning("%s: cannot move its Jira tickets: %s", subscription.name, e)
                self._failing[key] = str(e)

    def _check_steps(self, job: Job) -> None:
        """Log, once, each name in ``[jira.move]`` that is not a step of the job's pipe or an end."""
        known: set[str] = {*self._jobs.pipeline(job).steps, *END_STATES}
        for step in self._moves:
            if step not in known and (job.project, step) not in self._unknown:
                self._unknown.add((job.project, step))
                log.warning('%s: jira.move names "%s", which is not a step of pipe "%s"', job.project, step, job.pipe)

    def _write_comments(self, subscriptions: Mapping[str, Subscription]) -> None:
        # Where a comment failed this tick: the later ones there wait for it, and the other tracker's go on.
        waiting: set[tuple[str, IssueSource]] = set()
        for entry in self._jobs.store.outbox():
            subscription: Subscription | None = subscriptions.get(entry.project)
            if subscription is None or (entry.project, entry.issue_source) in waiting:
                continue
            key: str = f"{entry.project} {entry.issue_source} comments"
            issue: str = f"{TRACKERS[entry.issue_source]} issue {entry.issue_key}"
            try:
                if self._people is not None:
                    who: str = f"Only {_answerers(subscription)} answers this way."
                    entry = replace(entry, body=answered_by(entry.body, entry.issue_source, who))
                comment_id: int = self._sources[entry.issue_source].write(
                    subscription, entry, self._public_url, self._mentions(subscription, entry)
                )
            except FactoryError as e:
                final: bool = isinstance(e, CommentRefusedError)
                self._jobs.store.failed(entry.id, str(e), final=final)
                if not final:
                    waiting.add((entry.project, entry.issue_source))
                if self._failing.get(key) != str(e):
                    what: str = "gave up on a comment" if final else "a comment waits"
                    log.warning("%s: %s on %s: %s", entry.project, what, issue, e)
                self._failing[key] = str(e)
            else:
                self._jobs.store.sent(entry.id, comment_id)
                self._failing.pop(key, None)
                log.info("%s: commented on %s", job_key(entry.job_id), issue)

    def _mentions(self, subscription: Subscription, entry: Outgoing) -> list[str]:
        """Who to notify of a question: the members of the project's team, when its step is a maintainer's."""
        if self._people is None or entry.kind != "ask":
            return []
        job: Job = self._jobs.get(entry.job_id)
        if job.version != entry.version:  # the job moved on: nobody is waited for
            return []
        step = self._jobs.pipeline(job).steps.get(job.step)
        if step is None or not waits_for_maintainer(step):
            return []
        accounts: list[str] = self._people.team_accounts(subscription.team, entry.issue_source)
        return [a for a in accounts if not a.endswith("[bot]")][:MAX_MENTIONS]

    def _read_answers(
        self,
        subscriptions: Mapping[str, Subscription],
        still_open: Mapping[tuple[str, IssueSource], set[str]],
    ) -> None:
        for subscription in subscriptions.values():
            try:
                waiting: list[Job] = self._jobs.jobs(subscription.name, "waiting", 500)
            except FactoryError as e:  # the database is down: the next tick tries again
                log.warning("%s: %s", subscription.name, e)
                continue
            for job in waiting:
                if job.issue is None:
                    continue
                key: str = f"{job.key} reply"
                try:
                    self._answer(subscription, job, still_open.get((subscription.name, job.issue.source)))
                    self._failing.pop(key, None)
                except JobConflictError:
                    pass  # a person moved the job on the page meanwhile: nothing to answer
                except FactoryError as e:
                    if self._failing.get(key) != str(e):
                        log.warning("%s: %s", job.key, e)
                    self._failing[key] = str(e)

    def _read_pulls(self, subscriptions: Mapping[str, Subscription]) -> None:
        for subscription in subscriptions.values():
            try:
                open_jobs: list[Job] = [
                    job
                    for status in ("running", "waiting")
                    for job in self._jobs.jobs(subscription.name, status, 500)
                    if job.pr_number is not None
                ]
            except FactoryError as e:  # the database is down: the next tick tries again
                log.warning("%s: %s", subscription.name, e)
                continue
            for job in open_jobs:
                key: str = f"{job.key} pull request"
                try:
                    self._follow_pull(subscription, job)
                    self._failing.pop(key, None)
                except JobConflictError:
                    pass  # the job moved meanwhile, or ended: the next tick reads it again
                except FactoryError as e:
                    if self._failing.get(key) != str(e):
                        log.warning("%s: %s", job.key, e)
                    self._failing[key] = str(e)

    def _follow_pull(self, subscription: Subscription, job: Job) -> None:
        """End the job when its pull request was closed without merging, and go on from the merge when it was merged."""
        assert job.pr_number is not None
        state = self._github.pull_state(subscription.repo, job.pr_number)
        if state.merged:
            self._merged(job, state.merged_by)
            return
        if state.open:
            return
        closer: str | None = self._github.closed_by(subscription.repo, job.pr_number)
        by: str | None = f"github:{closer}" if closer else None
        who: str = f" by @{closer}" if closer else ""
        self._jobs.pr_closed(job.id, job.step, f"Pull request #{job.pr_number} was closed{who} without merging.", by)
        log.info("%s: pull request #%d closed: rejected", job.key, job.pr_number)

    def _tags(self, subscription: Subscription, decided: Iterable[HistoryEntry]) -> list[str]:
        """The labels of the project's team, and of who approved and who rejected the job."""
        tags: list[str] = [f"{TEAM_PREFIX}{subscription.team}"] if subscription.team else []
        for entry in decided:
            prefix: str = APPROVED_PREFIX if entry.outcome == "APPROVE" else REJECTED_PREFIX
            tags.append(f"{prefix}{self._username(entry)}")
        return list(dict.fromkeys(tags))

    def _username(self, entry: HistoryEntry) -> str:
        """The platform's username of who moved the job, else what their tracker calls them."""
        kind, _, account = (entry.by or "").partition(":")
        if kind == "user":
            return account
        access: Access | None = None if self._people is None else self._people.access_of_account(kind, account)
        if access is not None:
            return access.user.username
        return entry.by_name or account if kind == "jira" else account

    def _merged(self, job: Job, login: str) -> None:
        """Report a merge a person made on GitHub, at the first step that takes it: an agent finishes its step first.

        Once in a job: at a person's step after the merge, such as a failed check of the deploy, they decide.
        """
        if job.waiting_for or MERGED_BY_HAND not in outcomes(job, self._jobs.pipeline(job)):
            return  # a job that waits is moved once it goes on
        if any(entry.outcome == MERGED_BY_HAND and not entry.skipped for entry in job.history):
            return
        self._jobs.report(job.id, job.step, MERGED_BY_HAND, by=f"github:{login}" if login else None)
        log.info("%s: pull request #%s was merged by hand", job.key, job.pr_number)

    def _answer(self, subscription: Subscription, job: Job, still_open: set[str] | None) -> None:
        """Move a job that waits for the author if the author has answered, or the issue was closed, and a job that
        waits for a maintainer if one has answered with a ``/mfactory`` reply.

        ``still_open`` is the keys of the tracker's open labelled issues as read this tick, or None when they could not
        be read.
        """
        assert job.issue is not None
        if job.waiting_for:
            return  # what is written meanwhile is read once the job goes on
        pipeline = self._jobs.pipeline(job)
        step = pipeline.steps.get(job.step)
        asked: Asked | None = self._jobs.store.asked(job)
        if step is None or asked is None:  # asked is None: the question is not there yet
            return
        if waits_for_maintainer(step) and not waits_for_author(step):
            ask: str = str(step.options.get("ask") or f"a person to do {job.step}")
            self._maintainer(subscription, job, asked, ask, choices(job, pipeline))
            return
        if not waits_for_author(step):
            return
        source: TicketSource = self._sources[job.issue.source]
        takes: list[str] = outcomes(job, pipeline)
        author: str = job.issue.author.lower()  # GitHub's logins ignore case
        if "ANSWER" in takes and author:
            for reply in _after(source.replies(subscription, job.issue.key, asked), asked):
                if reply.author.lower() == author and reply.body.strip() and not is_ours(reply.body):
                    self._report(job, "ANSWER", reply.body, reply)
                    return
        if "REJECT" in takes and still_open is not None and job.issue.key not in still_open:
            # Absent from the list of open labelled issues: closed, or only unlabelled. The tracker says which.
            dropped: Dropped | None = source.dropped(subscription, job.issue)
            if dropped is not None:
                by: str | None = f"{job.issue.source}:{dropped.by}" if dropped.by else None
                self._jobs.report(job.id, job.step, "REJECT", dropped.reason, by)
                log.info("%s: rejected: %s", job.key, dropped.reason)

    def _maintainer(
        self, subscription: Subscription, job: Job, asked: Asked, ask: str, takes: Mapping[str, str]
    ) -> None:
        """Give the job the outcome of the first clear ``/mfactory`` reply after the question, by someone the tracker's
        source lets answer, and say on the issue how each one was read."""
        assert job.issue is not None
        source: TicketSource = self._sources[job.issue.source]
        replies: list[Reply] = source.replies(subscription, job.issue.key, asked)
        # Only the platform's own answers count as such: anyone can write a marker. When the question itself was deleted
        # nothing says who the platform is, and any marker counts, or it would answer one reply on every tick.
        us: str | None = next((r.author for r in replies if r.id == asked.comment_id), None)
        done: set[int | None] = {was_read(r.body) for r in replies if us is None or r.author == us}
        for reply in _after(replies, asked):
            text: str | None = None if is_ours(reply.body) else addressed(reply.body)
            key: tuple[IssueSource, int] = (source.name, reply.id)
            if text is None or key in self._refused or reply.id in done:
                continue
            if not self._may_command(subscription, source, reply.author):
                if self._people is not None:  # say why, once: the marker names the reply
                    source.reply(subscription, job.issue.key, reply_to(reply.id, self._refusal(subscription, source)))
                self._refused.add(key)
                continue
            if key not in self._unsent:
                named: str | None = outcome_named(text, takes)
                reading: Reading = self._read(job, ask, takes, text) if named is None else Reading(named)
                if reading.outcome is not None:
                    self._report(job, reading.outcome, text, reply)
                    if named is None:  # a model can read it wrong, so say how it did
                        self._tell(subscription, job, reply, reading.outcome, takes[reading.outcome])
                    return
                self._unsent[key] = (
                    f"{reading.said or 'It is not clear what you want.'}\n\nThe job still waits. Reply with "
                    f"`/mfactory` and what you want; it can take: {', '.join(o.lower() for o in takes)}."
                )
            source.reply(subscription, job.issue.key, reply_to(reply.id, self._unsent[key]))
            del self._unsent[key]

    def _may_command(self, subscription: Subscription, source: TicketSource, author: str) -> bool:
        """Whether ``author`` may answer a maintainer's step with a ``/mfactory`` reply."""
        if self._people is None:
            return source.may_command(subscription, author)
        access: Access | None = self._people.access_of_account(source.name, author)
        if access is None:
            return False
        return access.may_answer(("maintainer",), subscription.team, subscription.name, author=False)

    def _refusal(self, subscription: Subscription, source: TicketSource) -> str:
        return (
            f"Only {_answerers(subscription)} answers this way, and this {TRACKERS[source.name]} account is not "
            "linked to one. Link it on the platform's Account page, or ask them. The job still waits."
        )

    def _read(self, job: Job, ask: str, takes: Mapping[str, str], text: str) -> Reading:
        if not text:
            return Reading(None, "There is nothing after `/mfactory`.")
        return self._reader.read(job.project, ask, takes, text)

    def _report(self, job: Job, outcome: str, text: str, reply: Reply) -> None:
        """Move the job by a reply on its issue."""
        assert job.issue is not None
        by: str = f"{job.issue.source}:{reply.author}"
        name: str = reply.author_name
        if self._people is not None:
            access: Access | None = self._people.access_of_account(job.issue.source, reply.author)
            name = access.user.name if access is not None else name
        self._jobs.report(job.id, job.step, outcome, text, by, name)
        log.info("%s: %s by %s on issue %s", job.key, outcome, by, job.issue.key)

    def _tell(self, subscription: Subscription, job: Job, reply: Reply, outcome: str, to: str) -> None:
        """Say on the issue how a maintainer's reply was read."""
        assert job.issue is not None
        label: str = job.key
        said: str = f"Read as **{outcome.lower()}**: {label} goes on to `{to}`."
        try:
            self._sources[job.issue.source].reply(subscription, job.issue.key, reply_to(reply.id, said))
        except FactoryError as e:  # the job has moved, which is what matters
            log.warning("%s: cannot say how a reply was read: %s", label, e)


def _answerers(subscription: Subscription) -> str:
    """Who may answer a maintainer's step of the project, as a comment names them."""
    if not subscription.team:
        return "a user of the platform"
    return f"a member of team `{subscription.team}`, someone on a job desk with this project or an organization admin"


def _after(replies: list[Reply], asked: Asked) -> list[Reply]:
    """The replies written after the question. Their order says so: only GitHub promises that ids grow, which is what is
    left to go by when the question was deleted."""
    if asked.comment_id is None:
        return replies
    at: int | None = next((i for i, reply in enumerate(replies) if reply.id == asked.comment_id), None)
    return [reply for reply in replies if reply.id > asked.comment_id] if at is None else replies[at + 1 :]
