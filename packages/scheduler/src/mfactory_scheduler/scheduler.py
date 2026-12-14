"""The scheduler's loop: each project's labelled issues become jobs, once, and the jobs' comments are written.

It only reads and writes GitHub and calls ``JobService``: a job is made by ``create_from_issue``, so the engine's rules
apply as they do to a job made by hand. An issue gives one job, ever: the store refuses a second job for the
same issue, so a second poll, a second copy of the scheduler, or a label taken off and put on again makes nothing.
A project that cannot be read (not found, rate limit, its pipe broken) is logged and skipped; the others go on.

A job from an issue that waits for a person, or ends, owes its issue a comment. The store keeps it in the outbox
with the move that made it; the scheduler writes the outbox oldest first, once. A comment carries a hidden marker, and
the scheduler looks for it on the issue before writing, so a crash between writing and marking it sent writes nothing
twice. A comment that fails (no permission to write, a rate limit) stays in the outbox with the reason on the job's
``note``, and the project's later comments wait for it so an issue's comments stay in order; it is tried again on the
next tick.
"""

import logging
import threading
from collections.abc import Callable, Mapping

from mfactory_core.errors import FactoryError
from mfactory_core.github import GitHubError, GitHubIssues, Issue
from mfactory_core.jobs import Job, JobService, Outgoing
from mfactory_core.jobs.comments import marker, name_of, render
from mfactory_core.projects import ProjectSet, Subscription
from mfactory_scheduler.lock import AdvisoryLock

log = logging.getLogger("mfactory.scheduler")


class Scheduler:
    def __init__(
        self,
        projects: Callable[[], ProjectSet],
        github: GitHubIssues,
        jobs: JobService,
        label: str,
        public_url: str = "",
    ) -> None:
        """``projects`` is asked on every tick, so a project added to the home is followed at once.

        ``label`` is the platform's ``[issues] label``: what an issue needs unless its project names another.
        ``public_url`` is the page's address, which a comment links to; no link while it is empty.
        """
        self._projects = projects
        self._github = github
        self._jobs = jobs
        self._label = label
        self._public_url = public_url
        self._failing: dict[str, str] = {}  # project -> the last reason it was skipped, so a repeat is not logged again

    def tick(self) -> list[Job]:
        """Make the jobs that are missing, in every project that takes issues, then write the comments that are due.

        Returns the new jobs.
        """
        subscriptions: Mapping[str, Subscription] = self._projects().subscriptions
        created: list[Job] = []
        for subscription in subscriptions.values():
            if not subscription.issues:
                continue
            try:
                created += self._follow(subscription)
                self._failing.pop(subscription.name, None)
            except FactoryError as e:
                if self._failing.get(subscription.name) != str(e):
                    log.warning("%s: skipped: %s", subscription.name, e)
                self._failing[subscription.name] = str(e)
        self._write_comments(subscriptions)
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
                stop.wait(interval)
        finally:
            lock.release()

    def _follow(self, subscription: Subscription) -> list[Job]:
        label: str = subscription.issue_label or self._label
        issues: list[Issue] = self._github.issues(subscription.repo, label)
        made: list[Job] = []
        for issue in sorted(issues, key=lambda i: i.number):  # the oldest first, so numbers follow the order opened
            job: Job | None = self._jobs.create_from_issue(subscription.name, None, issue)
            if job is not None:
                log.info("%s #%d: made from issue #%d, %s", subscription.name, job.number, issue.number, issue.url)
                made.append(job)
        return made

    def _write_comments(self, subscriptions: Mapping[str, Subscription]) -> None:
        waiting: set[str] = set()  # projects with a comment that failed this tick: their later comments wait for it
        for entry in self._jobs.store.outbox():
            subscription: Subscription | None = subscriptions.get(entry.project)
            if subscription is None or entry.project in waiting:
                continue
            key: str = f"{entry.project} comments"
            try:
                self._write(subscription.repo, entry)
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
                self._jobs.store.sent(entry.id)
                self._failing.pop(key, None)
                log.info("%s: commented on issue #%d", name_of(entry.project, entry.number), entry.issue_number)

    def _write(self, repo: str, entry: Outgoing) -> None:
        """Write the comment, unless the issue already has it: a try that wrote it and then failed to say so."""
        seen = self._github.comments(repo, entry.issue_number, entry.created_at)
        if not any(marker(entry) in comment.body for comment in seen):
            self._github.comment(repo, entry.issue_number, render(entry, self._public_url))
