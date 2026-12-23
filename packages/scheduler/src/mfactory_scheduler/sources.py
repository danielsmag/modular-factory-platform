"""Where jobs come from: the trackers whose open, labelled issues become a project's jobs, and that hear how they go.

A ``TicketSource`` answers for one tracker. ``GitHubSource`` reads the project's own repository. ``JiraSource`` reads
Jira with the ``jira_default`` connection: the tickets of any Jira project (``anywhere``), which ``routing.py`` finds a
project for, and those of a Jira project that a project's ``jira:`` key names, which are that project's.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final, Protocol

from mfactory_core.errors import FactoryError
from mfactory_core.github import GitHubError, GitHubIssues, Issue
from mfactory_core.home import JiraSettings
from mfactory_core.jira import JiraError, JiraStatus, JiraTicket, JiraTickets
from mfactory_core.jobs import Asked, IssueRef, IssueSource, Outgoing, Ticket
from mfactory_core.jobs.comments import hidden_marker, marker, render, shown_marker
from mfactory_core.pipes.graph import END_STATES
from mfactory_core.projects import JiraFollow, Subscription

log = logging.getLogger("mfactory.scheduler")

STATUS_PREFIX: Final = "mfactory:"
"""Starts the one label that says where an issue's job is. Labels that start with it belong to the platform."""
LABEL_MAX: Final = 50
"""The longest label name GitHub takes."""


class CommentRefusedError(FactoryError):
    """The tracker will never take the comment, such as one on a deleted issue: there is no use in trying again."""


@dataclass(frozen=True, slots=True)
class Reply:
    """A comment on an issue, by anyone, the platform included. It is data."""

    id: int
    author: str
    """As ``IssueRef.author`` identifies people. Empty when the tracker does not say."""
    body: str
    """With the platform's marker, if it has one, as a hidden line."""
    author_name: str = ""


@dataclass(frozen=True, slots=True)
class Dropped:
    """The issue was closed, which rejects a job that waits for its author."""

    reason: str
    by: str | None = None
    """Who closed it, when the tracker says."""


class TicketSource(Protocol):
    @property
    def name(self) -> IssueSource: ...

    def follows(self, subscription: Subscription) -> bool:
        """True when the project takes jobs from this tracker."""
        ...

    def tickets(self, subscription: Subscription) -> list[Ticket]:
        """The project's open labelled issues, the oldest first, so job numbers follow the order they were opened in.

        Raises FactoryError when they cannot be read now.
        """
        ...

    def write(self, subscription: Subscription, entry: Outgoing, public_url: str) -> int:
        """Write the comment, unless the issue already has it: a try that wrote it and then failed to say so.

        Returns the tracker's id for the comment. Raises CommentRefusedError when no later try can write it.
        """
        ...

    def replies(self, subscription: Subscription, key: str, asked: Asked) -> list[Reply]:
        """The issue's comments since the question or before it, in the order they were written."""
        ...

    def reply(self, subscription: Subscription, key: str, body: str) -> None:
        """Write a comment of the platform's that is not in the outbox."""
        ...

    def may_command(self, subscription: Subscription, author: str) -> bool:
        """True when ``author`` may answer a maintainer's step with a ``/mfactory`` reply."""
        ...

    def dropped(self, subscription: Subscription, issue: IssueRef) -> Dropped | None:
        """Whether the issue was closed in a way that answers for its author. None while it was not."""
        ...

    def show_status(self, subscription: Subscription, key: str, status: str) -> None:
        """Give the issue the one label that says where its job is, and take the one before it off."""
        ...


class GitHubSource:
    name: IssueSource = "github"

    def __init__(self, github: GitHubIssues, label: str) -> None:
        """``label`` is what an issue needs unless its project names another."""
        self._github = github
        self._label = label

    def follows(self, subscription: Subscription) -> bool:
        return subscription.issues

    def tickets(self, subscription: Subscription) -> list[Ticket]:
        issues: list[Issue] = self._github.issues(subscription.repo, subscription.issue_label or self._label)
        return [
            Ticket(IssueRef(str(issue.number), issue.url, issue.author), issue.title, issue.body)
            for issue in sorted(issues, key=lambda i: i.number)
        ]

    def write(self, subscription: Subscription, entry: Outgoing, public_url: str) -> int:
        repo, number = subscription.repo, int(entry.issue_key)
        try:
            for comment in self._github.comments(repo, number, entry.created_at):
                if marker(entry) in comment.body:
                    return comment.id
            return self._github.comment(repo, number, render(entry, public_url))
        except GitHubError as e:
            if e.status == 410:  # the issue is gone
                raise CommentRefusedError(str(e)) from e
            raise

    def replies(self, subscription: Subscription, key: str, asked: Asked) -> list[Reply]:
        found = self._github.comments(subscription.repo, int(key), asked.at)
        return [Reply(comment.id, comment.author, comment.body) for comment in found]

    def reply(self, subscription: Subscription, key: str, body: str) -> None:
        self._github.comment(subscription.repo, int(key), body)

    def may_command(self, subscription: Subscription, author: str) -> bool:
        return self._github.can_push(subscription.repo, author)

    def dropped(self, subscription: Subscription, issue: IssueRef) -> Dropped | None:
        closer: str | None = self._github.closed_by(subscription.repo, int(issue.key))
        if closer is None or closer.lower() != issue.author.lower():
            return None  # still open, or closed by someone else: a maintainer has the page
        return Dropped("The issue's author closed it on GitHub, so the job was rejected.", closer)

    def show_status(self, subscription: Subscription, key: str, status: str) -> None:
        repo, number = subscription.repo, int(key)
        wanted: str = f"{STATUS_PREFIX} {status}"[:LABEL_MAX]
        try:
            found: list[str] = self._github.labels(repo, number)
            if wanted not in found:
                self._github.add_label(repo, number, wanted)
            for label in found:
                if label.startswith(f"{STATUS_PREFIX} ") and label != wanted:
                    self._github.remove_label(repo, number, label)
        except GitHubError as e:
            if e.status != 410:  # the issue is gone: there is nothing left to label
                raise


class JiraSource:
    name: IssueSource = "jira"

    def __init__(self, jira: Callable[[], JiraTickets | None], label: str, settings: JiraSettings) -> None:
        """``jira`` is asked each time, so a connection added in the web is used at once. None: there is none.

        ``label`` is what a ticket needs unless ``settings`` or its project names another.
        """
        self._jira = jira
        self._label = settings.label or label
        self._settings = settings

    def follows(self, subscription: Subscription) -> bool:
        return subscription.jira is not None

    def tickets(self, subscription: Subscription) -> list[Ticket]:
        follow: JiraFollow | None = subscription.jira
        assert follow is not None  # follows() said so
        found = self._client().tickets(
            follow.project, follow.label or self._label, open_sprint=follow.open_sprint, statuses=follow.statuses
        )
        return [ticket_of(ticket) for ticket in found]

    def anywhere(self) -> list[JiraTicket] | None:
        """The open labelled tickets of every Jira project the account sees, oldest first. None when Jira is not
        connected, or the settings say to take none."""
        jira: JiraTickets | None = self._jira() if self._settings.enabled else None
        if jira is None:
            return None
        open_sprint: bool = self._settings.sprint == "open"
        return jira.tickets(None, self._label, open_sprint=open_sprint, statuses=self._settings.statuses)

    def moves(self, subscription: Subscription) -> Mapping[str, str]:
        """The status a ticket gets at each step: the project's own ``move``, else the platform's."""
        return (subscription.jira.move if subscription.jira is not None else {}) or self._settings.move

    def write(self, subscription: Subscription, entry: Outgoing, public_url: str) -> int:
        jira: JiraTickets = self._client()
        try:
            for comment in jira.comments(entry.issue_key):
                if marker(entry) in hidden_marker(comment.body):
                    return comment.id
            return jira.comment(entry.issue_key, shown_marker(render(entry, public_url)))
        except JiraError as e:
            if e.status in (400, 404, 413):  # not a comment it takes, the ticket is gone, or it is too long
                raise CommentRefusedError(str(e)) from e
            raise

    def replies(self, subscription: Subscription, key: str, asked: Asked) -> list[Reply]:
        return self.thread(key)

    def reply(self, subscription: Subscription, key: str, body: str) -> None:
        self.say(key, body)

    def thread(self, key: str) -> list[Reply]:
        """The ticket's comments, in the order they were written."""
        return [Reply(c.id, c.author, hidden_marker(c.body), c.author_name) for c in self._client().comments(key)]

    def say(self, key: str, body: str) -> None:
        self._client().comment(key, shown_marker(body))

    def may_command(self, subscription: Subscription, author: str) -> bool:
        return True  # whoever Jira lets comment on the ticket

    def dropped(self, subscription: Subscription, issue: IssueRef) -> Dropped | None:
        status: JiraStatus = self._client().status(issue.key)
        if not status.done:
            return None  # it only left the label, the sprint or the statuses its project follows
        moves: Mapping[str, str] = self.moves(subscription)
        if any(_same(status.name, to) for step, to in moves.items() if step not in END_STATES):
            return None  # the platform itself puts tickets of open jobs there
        return Dropped(f"The ticket was moved to {status.name} in Jira, so the job was rejected.")

    def move(self, key: str, status: str) -> str:
        """Give the ticket ``status``, by a transition its workflow allows.

        Returns "" when the ticket has it, or why it cannot. Raises FactoryError when a later try may work.
        """
        jira: JiraTickets = self._client()
        try:
            now: JiraStatus = jira.status(key)
            if _same(now.name, status):
                return ""
            transition = next((t for t in jira.transitions(key) if _same(t.to, status)), None)
            if transition is None:
                return f"Jira does not let the jira_default account move {key} from {now.name} to {status}"
            jira.move(key, transition.id)
        except JiraError as e:
            if e.status in (400, 404, 422):  # the transition needs a field, or the ticket is gone
                return f"{key} was not moved to {status}: {e}"
            raise
        return ""

    def show_status(self, subscription: Subscription, key: str, status: str) -> None:
        jira: JiraTickets = self._client()
        wanted: str = "-".join(f"{STATUS_PREFIX}{status}".split())  # a Jira label has no spaces
        try:
            found: list[str] = jira.labels(key)
            old: list[str] = [label for label in found if label.startswith(STATUS_PREFIX) and label != wanted]
            if wanted not in found or old:
                jira.change_labels(key, [] if wanted in found else [wanted], old)
        except JiraError as e:
            if e.status not in (400, 404):
                raise
            # The ticket is gone, or it cannot be edited, as a workflow can say of one that is done.
            log.warning("%s: cannot label it: %s", key, e)

    def _client(self) -> JiraTickets:
        jira: JiraTickets | None = self._jira()
        if jira is None:
            raise JiraError("Jira is not connected: add a jira_default connection in Settings")
        return jira


def ticket_of(found: JiraTicket) -> Ticket:
    return Ticket(IssueRef(found.key, found.url, found.reporter, "jira", found.reporter_name), found.title, found.text)


def _same(status: str, other: str) -> bool:
    """Whether two status names are one: Jira does not let two differ only in case."""
    return status.strip().casefold() == other.strip().casefold()
