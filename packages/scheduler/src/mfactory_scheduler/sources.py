"""Where jobs come from: the trackers whose open, labelled issues become a project's jobs.

A ``TicketSource`` answers for one tracker. ``GitHubSource`` reads the project's own repository; ``JiraSource`` reads
the Jira project its ``jira:`` key names, with the ``jira_default`` connection.
"""

from collections.abc import Callable
from typing import Protocol

from mfactory_core.github import GitHubIssues, Issue
from mfactory_core.jira import JiraError, JiraTickets
from mfactory_core.jobs import IssueRef, IssueSource, Ticket
from mfactory_core.projects import JiraFollow, Subscription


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


class JiraSource:
    name: IssueSource = "jira"

    def __init__(self, jira: Callable[[], JiraTickets | None], label: str) -> None:
        """``jira`` is asked each time, so a connection added in the web is used at once. None: there is none."""
        self._jira = jira
        self._label = label

    def follows(self, subscription: Subscription) -> bool:
        return subscription.jira is not None

    def tickets(self, subscription: Subscription) -> list[Ticket]:
        follow: JiraFollow | None = subscription.jira
        assert follow is not None  # follows() said so
        jira: JiraTickets | None = self._jira()
        if jira is None:
            raise JiraError("Jira is not connected: add a jira_default connection in Settings")
        found = jira.tickets(
            follow.project, follow.label or self._label, open_sprint=follow.open_sprint, statuses=follow.statuses
        )
        return [
            Ticket(IssueRef(t.key, t.url, t.reporter, "jira", t.reporter_name), t.title, t.text) for t in found
        ]
