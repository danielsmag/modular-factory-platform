"""The scheduler's loop: each project's labelled issues become jobs, once.

It only reads GitHub and calls ``JobService``: a job is made by ``create_from_issue``, so the engine's rules
apply as they do to a job made by hand. An issue gives one job, ever: the store refuses a second job for the
same issue, so a second poll, a second copy of the scheduler, or a label taken off and put on again makes nothing.
A project that cannot be read (not found, rate limit, its pipe broken) is logged and skipped; the others go on.
"""

import logging
import threading
from collections.abc import Callable

from mfactory_core.errors import FactoryError
from mfactory_core.github import GitHubIssues, Issue
from mfactory_core.jobs import Job, JobService
from mfactory_core.projects import ProjectSet, Subscription
from mfactory_scheduler.lock import AdvisoryLock

log = logging.getLogger("mfactory.scheduler")


class Scheduler:
    def __init__(
        self, projects: Callable[[], ProjectSet], github: GitHubIssues, jobs: JobService, label: str
    ) -> None:
        """``projects`` is asked on every tick, so a project added to the home is followed at once.

        ``label`` is the platform's ``[issues] label``: what an issue needs unless its project names another.
        """
        self._projects = projects
        self._github = github
        self._jobs = jobs
        self._label = label
        self._failing: dict[str, str] = {}  # project -> the last reason it was skipped, so a repeat is not logged again

    def tick(self) -> list[Job]:
        """Make the jobs that are missing, in every project that takes issues. Returns the new ones."""
        created: list[Job] = []
        for subscription in self._projects().subscriptions.values():
            if not subscription.issues:
                continue
            try:
                created += self._follow(subscription)
                self._failing.pop(subscription.name, None)
            except FactoryError as e:
                if self._failing.get(subscription.name) != str(e):
                    log.warning("%s: skipped: %s", subscription.name, e)
                self._failing[subscription.name] = str(e)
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
