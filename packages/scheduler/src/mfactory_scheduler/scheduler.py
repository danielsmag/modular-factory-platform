"""The scheduler's loop: each project's labelled issues become jobs, once, and the jobs' comments are written.

It only reads and writes the trackers and calls ``JobService``: a job is made by ``create_from_issue``, so the
engine's rules apply as they do to a job made by hand. An issue gives one job, ever: the store refuses a second job
for the same issue, so a second poll, a second copy of the scheduler, or a label taken off and put on again makes
nothing. A project with a ``jira:`` key takes the labelled tickets of its Jira project the same way (``sources.py``).
Nothing is written on a Jira ticket or read back from it yet: what follows is about GitHub issues. A project that
cannot be read (not found, rate limit, its pipe broken) is logged and skipped; the others go on.

A job from an issue that waits for a person, or ends, owes its issue a comment. The store keeps it in the outbox
with the move that made it; the scheduler writes the outbox oldest first, once. A comment carries a hidden marker, and
the scheduler looks for it on the issue before writing, so a crash between writing and marking it sent writes nothing
twice. A comment that fails (no permission to write, a rate limit) stays in the outbox with the reason on the job's
``note``, and the project's later comments wait for it so an issue's comments stay in order; it is tried again on the
next tick.

A job that waits at a step for the author answers from the issue. The first comment written after the platform's
question (GitHub's ids only grow, so "after" is exact) by the author of the issue, and not by the platform itself,
is the answer: the job takes ``ANSWER`` with its text, and the step's file is that text. Someone else's comment is
not an answer, so ``who`` is enforced here, because GitHub knows who wrote a comment. When the author closes the
issue, the job takes ``REJECT`` if the step takes it.

A job that waits for a maintainer answers from the issue too: a reply after the question that starts with ``/mfactory``,
by someone who can push to the repository, says in their own words what they want. A model reads which of the step's
outcomes that is (``replies.py``), the job takes it, and the words are the step's file. The scheduler answers on the
issue with how it read the reply, or with what it could not tell, in which case the job waits on. That answer names the
reply it is about in a hidden marker, so a reply is read once. Such a reply from anyone else is ignored.

An issue also carries one label that says where its job is: ``mfactory: `` and the job's step, or how it ended
(``mfactory: spec-approval``, ``mfactory: rejected``). The scheduler sets it on each tick and takes the one before it
off; other labels are left alone. It keeps what it has set in memory, so a restart reads each issue's labels once.

The scheduler also keeps the trace tidy: on start and then once a day it removes the events of the runs that ended
more than ``[trace] keep_days`` ago (the run itself stays, with its tokens and cost). It is the one copy that holds
the lock, so it is the one that does it.
"""

import logging
import threading
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Final, Protocol

from mfactory_core.errors import FactoryError
from mfactory_core.github import Comment, GitHubError, GitHubIssues, GitHubPullState
from mfactory_core.jira import JiraTickets
from mfactory_core.jobs import Asked, Job, JobConflictError, JobService, Outgoing, Ticket, TraceStore, outcomes
from mfactory_core.jobs.comments import (
    addressed,
    choices,
    is_ours,
    marker,
    name_of,
    outcome_named,
    render,
    reply_to,
    waits_for_author,
    waits_for_maintainer,
    was_read,
)
from mfactory_core.projects import ProjectSet, Subscription
from mfactory_scheduler.lock import AdvisoryLock
from mfactory_scheduler.replies import Reading, ReplyReader
from mfactory_scheduler.sources import GitHubSource, JiraSource, TicketSource

log = logging.getLogger("mfactory.scheduler")

PRUNE_SECONDS: Final = 24 * 60 * 60
"""How often the trace is pruned."""
STATUS_PREFIX: Final = "mfactory: "
"""Starts the one label that says where an issue's job is. Labels that start with it belong to the platform."""
LABEL_MAX: Final = 50
"""The longest label name GitHub takes."""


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
    ) -> None:
        """``projects`` is asked on every tick, so a project added to the home is followed at once.

        ``reader`` says what a maintainer's reply means.
        ``label`` is the platform's ``[issues] label``: what an issue needs unless its project names another.
        ``public_url`` is the page's address, which a comment links to; no link while it is empty.
        ``traces`` and ``keep_days`` (``[trace] keep_days``; 0 keeps for good) say what to prune, and how old.
        ``jira`` gives the reader of Jira's tickets, or None while Jira is not connected.
        """
        self._projects = projects
        self._github = github
        self._jobs = jobs
        self._reader = reader
        self._sources: tuple[TicketSource, ...] = (GitHubSource(github, label), JiraSource(jira, label))
        self._public_url = public_url
        self._traces = traces
        self._keep_days = keep_days
        self._clock = clock
        self._monotonic = monotonic
        self._next_prune: float = 0.0
        self._failing: dict[str, str] = {}  # project -> the last reason it was skipped, so a repeat is not logged again
        self._refused: set[int] = set()  # replies by people who cannot push: asked once, not on every tick
        self._unsent: dict[int, str] = {}  # what to say to a reply that was not clear, until it is on the issue
        self._labelled: dict[int, str] = {}  # job id -> the status label its issue has

    def tick(self) -> list[Job]:
        """Make the jobs that are missing, in every project that takes issues, write the comments that are due, then
        read the issues for the answers the jobs wait for.

        Returns the new jobs.
        """
        subscriptions: Mapping[str, Subscription] = self._projects().subscriptions
        created: list[Job] = []
        still_open: dict[str, set[int]] = {}  # project -> the numbers of its open labelled GitHub issues, when read
        for subscription in subscriptions.values():
            for source in self._sources:
                if not source.follows(subscription):
                    continue
                key: str = f"{subscription.name} {source.name}"
                try:
                    tickets: list[Ticket] = source.tickets(subscription)
                    created += self._make(subscription, tickets)
                    if source.name == "github":
                        still_open[subscription.name] = {t.ref.number for t in tickets if t.ref.number is not None}
                    self._failing.pop(key, None)
                except FactoryError as e:
                    if self._failing.get(key) != str(e):
                        log.warning("%s: its %s issues are skipped: %s", subscription.name, source.name, e)
                    self._failing[key] = str(e)
        self._write_comments(subscriptions)
        self._read_answers(subscriptions, still_open)
        self._read_pulls(subscriptions)
        self._label_issues(subscriptions)  # last, so a move made above shows on this tick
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
                stop.wait(interval)
        finally:
            lock.release()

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

    def _make(self, subscription: Subscription, tickets: list[Ticket]) -> list[Job]:
        """The jobs of the tickets that had none."""
        made: list[Job] = []
        for ticket in tickets:
            job: Job | None = self._jobs.create_from_issue(subscription.name, None, ticket)
            if job is not None:
                log.info("%s: made from %s", name_of(subscription.name, job.number), ticket.ref.url)
                made.append(job)
        return made

    def _label_issues(self, subscriptions: Mapping[str, Subscription]) -> None:
        for subscription in subscriptions.values():
            key: str = f"{subscription.name} labels"
            try:
                for job in self._jobs.jobs(subscription.name, None, 500):
                    if job.issue is None or job.issue.number is None:
                        continue
                    wanted: str = f"{STATUS_PREFIX}{job.step if job.open else job.status}"[:LABEL_MAX]
                    if self._labelled.get(job.id) != wanted:
                        self._label_issue(subscription.repo, job.issue.number, wanted)
                        self._labelled[job.id] = wanted
                self._failing.pop(key, None)
            except FactoryError as e:  # no permission, a rate limit, the database: the next tick tries again
                if self._failing.get(key) != str(e):
                    log.warning("%s: cannot label its issues: %s", subscription.name, e)
                self._failing[key] = str(e)

    def _label_issue(self, repo: str, number: int, wanted: str) -> None:
        try:
            found: list[str] = self._github.labels(repo, number)
            if wanted not in found:
                self._github.add_label(repo, number, wanted)
            for label in found:
                if label.startswith(STATUS_PREFIX) and label != wanted:
                    self._github.remove_label(repo, number, label)
        except GitHubError as e:
            if e.status != 410:  # the issue is gone: there is nothing left to label
                raise

    def _write_comments(self, subscriptions: Mapping[str, Subscription]) -> None:
        waiting: set[str] = set()  # projects with a comment that failed this tick: their later comments wait for it
        for entry in self._jobs.store.outbox():
            subscription: Subscription | None = subscriptions.get(entry.project)
            if subscription is None or entry.project in waiting:
                continue
            key: str = f"{entry.project} comments"
            try:
                comment_id: int = self._write(subscription.repo, entry)
            except GitHubError as e:
                final: bool = e.status == 410  # the issue is gone: no later try can write it
                self._jobs.store.failed(entry.id, str(e), final=final)
                if not final:
                    waiting.add(entry.project)
                if self._failing.get(key) != str(e):
                    what: str = "gave up on a comment" if final else "a comment waits"
                    log.warning("%s: %s on issue #%d: %s", entry.project, what, entry.issue_number, e)
                self._failing[key] = str(e)
            else:
                self._jobs.store.sent(entry.id, comment_id)
                self._failing.pop(key, None)
                log.info("%s: commented on issue #%d", name_of(entry.project, entry.number), entry.issue_number)

    def _write(self, repo: str, entry: Outgoing) -> int:
        """Write the comment, unless the issue already has it: a try that wrote it and then failed to say so.

        Returns GitHub's id for the comment.
        """
        for comment in self._github.comments(repo, entry.issue_number, entry.created_at):
            if marker(entry) in comment.body:
                return comment.id
        return self._github.comment(repo, entry.issue_number, render(entry, self._public_url))

    def _read_answers(self, subscriptions: Mapping[str, Subscription], still_open: Mapping[str, set[int]]) -> None:
        for subscription in subscriptions.values():
            try:
                waiting: list[Job] = self._jobs.jobs(subscription.name, "waiting", 500)
            except FactoryError as e:  # the database is down: the next tick tries again
                log.warning("%s: %s", subscription.name, e)
                continue
            for job in waiting:
                if job.issue is None or job.issue.number is None:
                    continue
                key: str = f"{name_of(job.project, job.number)} reply"
                try:
                    self._answer(subscription, job, still_open.get(subscription.name))
                    self._failing.pop(key, None)
                except JobConflictError:
                    pass  # a person moved the job on the page meanwhile: nothing to answer
                except FactoryError as e:
                    if self._failing.get(key) != str(e):
                        log.warning("%s: %s", name_of(job.project, job.number), e)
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
                key: str = f"{name_of(job.project, job.number)} pull request"
                try:
                    self._close_if_dropped(subscription, job)
                    self._failing.pop(key, None)
                except JobConflictError:
                    pass  # the job moved meanwhile, or ended: the next tick reads it again
                except FactoryError as e:
                    if self._failing.get(key) != str(e):
                        log.warning("%s: %s", name_of(job.project, job.number), e)
                    self._failing[key] = str(e)

    def _close_if_dropped(self, subscription: Subscription, job: Job) -> None:
        """End the job when its pull request was closed without merging."""
        assert job.pr_number is not None
        state = self._github.pull_state(subscription.repo, job.pr_number)
        if state.open or state.merged:
            return
        closer: str | None = self._github.closed_by(subscription.repo, job.pr_number)
        by: str | None = f"github:{closer}" if closer else None
        who: str = f" by @{closer}" if closer else ""
        self._jobs.pr_closed(job.id, job.step, f"Pull request #{job.pr_number} was closed{who} without merging.", by)
        log.info("%s: pull request #%d closed: rejected", name_of(job.project, job.number), job.pr_number)

    def _answer(self, subscription: Subscription, job: Job, still_open: set[int] | None) -> None:
        """Move a job that waits for the author if the author has answered, or closed the issue, and a job that waits
        for a maintainer if one has answered with a ``/mfactory`` reply.

        ``still_open`` is the project's open labelled issues as read this tick, or None when they could not be read.
        """
        assert job.issue is not None and job.issue.number is not None
        pipeline = self._jobs.pipeline(job)
        step = pipeline.steps.get(job.step)
        asked: Asked | None = self._jobs.store.asked(job)
        if step is None or asked is None:  # asked is None: the question is not there yet
            return
        repo: str = subscription.repo
        if waits_for_maintainer(step) and not waits_for_author(step):
            ask: str = str(step.options.get("ask") or f"a person to do {job.step}")
            self._maintainer(repo, job, asked, ask, choices(job, pipeline))
            return
        if not waits_for_author(step):
            return
        takes: list[str] = outcomes(job, pipeline)
        author: str = job.issue.author.lower()
        if "ANSWER" in takes:
            for comment in self._github.comments(repo, job.issue.number, asked.at):
                if self._is_answer(comment, asked, author):
                    self._jobs.report(job.id, job.step, "ANSWER", comment.body, f"github:{comment.author}")
                    log.info("%s: answered by @%s on issue #%d", name_of(job.project, job.number), comment.author,
                             job.issue.number)
                    return
        if "REJECT" in takes and still_open is not None and job.issue.number not in still_open:
            # Absent from the list of open labelled issues: closed, or only unlabelled. GitHub says which.
            closer: str | None = self._github.closed_by(repo, job.issue.number)
            if closer is not None and closer.lower() == author:
                self._jobs.report(
                    job.id, job.step, "REJECT", "The issue's author closed it on GitHub, so the job was rejected.",
                    f"github:{closer}",
                )
                label: str = name_of(job.project, job.number)
                log.info("%s: @%s closed issue #%d: rejected", label, closer, job.issue.number)

    def _maintainer(self, repo: str, job: Job, asked: Asked, ask: str, takes: Mapping[str, str]) -> None:
        """Give the job the outcome of the first clear ``/mfactory`` reply after the question, by someone who can push
        to ``repo``, and say on the issue how each one was read."""
        assert job.issue is not None and job.issue.number is not None
        comments: list[Comment] = self._github.comments(repo, job.issue.number, asked.at)
        # Only the platform's own answers count as such: anyone can write a marker.
        us: str | None = next((c.author for c in comments if c.id == asked.comment_id), None)
        done: set[int | None] = {was_read(c.body) for c in comments if c.author == us}
        for comment in comments:
            if (asked.comment_id is not None and comment.id <= asked.comment_id) or is_ours(comment.body):
                continue
            text: str | None = addressed(comment.body)
            if text is None or comment.id in self._refused or comment.id in done:
                continue
            if not self._github.can_push(repo, comment.author):
                self._refused.add(comment.id)
                continue
            if comment.id not in self._unsent:
                named: str | None = outcome_named(text, takes)
                reading: Reading = self._read(job, ask, takes, text) if named is None else Reading(named)
                if reading.outcome is not None:
                    self._take(repo, job, comment, reading.outcome, takes, text, tell=named is None)
                    return
                self._unsent[comment.id] = (
                    f"{reading.said or 'It is not clear what you want.'}\n\nThe job still waits. Reply with "
                    f"`/mfactory` and what you want; it can take: {', '.join(o.lower() for o in takes)}."
                )
            self._github.comment(repo, job.issue.number, reply_to(comment.id, self._unsent[comment.id]))
            del self._unsent[comment.id]

    def _read(self, job: Job, ask: str, takes: Mapping[str, str], text: str) -> Reading:
        if not text:
            return Reading(None, "There is nothing after `/mfactory`.")
        return self._reader.read(job.project, ask, takes, text)

    def _take(
        self, repo: str, job: Job, comment: Comment, outcome: str, takes: Mapping[str, str], text: str, *, tell: bool
    ) -> None:
        """Move the job by a maintainer's reply. ``tell`` says how it was read, as a model can read it wrong."""
        assert job.issue is not None and job.issue.number is not None
        self._jobs.report(job.id, job.step, outcome, text, f"github:{comment.author}")
        label: str = name_of(job.project, job.number)
        log.info("%s: @%s gave %s on issue #%d", label, comment.author, outcome, job.issue.number)
        if not tell:
            return
        said: str = f"Read as **{outcome.lower()}**: {label} goes on to `{takes[outcome]}`."
        try:
            self._github.comment(repo, job.issue.number, reply_to(comment.id, said))
        except GitHubError as e:  # the job has moved, which is what matters
            log.warning("%s: cannot say how a reply was read: %s", label, e)

    @staticmethod
    def _is_answer(comment: Comment, asked: Asked, author: str) -> bool:
        """After the question, by the issue's author (GitHub logins ignore case), and not one the platform wrote."""
        return (
            (asked.comment_id is None or comment.id > asked.comment_id)
            and comment.author.lower() == author
            and not is_ours(comment.body)
            and bool(comment.body.strip())
        )
