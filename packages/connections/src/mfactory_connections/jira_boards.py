"""The Jira readers for the ``jira_default`` connection: the Board's, and the scheduler's."""

from typing import Final

from mfactory_connections.base import ConnectionsError
from mfactory_connections.service import ConnectionsState
from mfactory_connections.types import JiraConnection
from mfactory_core.jira import HttpJiraBoards, HttpJiraTickets, JiraAccess, JiraBoards, JiraTickets

JIRA_CONNECTION: Final = "jira_default"


def _access(state: ConnectionsState) -> JiraAccess | None:
    """The site and account of the ``jira_default`` connection, or None when there is none."""
    if state.service is None:
        return None
    try:
        found = state.service.find(JIRA_CONNECTION)
    except ConnectionsError:
        return None
    if found is None or not isinstance(found.connection, JiraConnection):
        return None
    connection: JiraConnection = found.connection
    return JiraAccess(connection.value("url"), connection.value("email"), connection.value("token"))


class JiraConnectionBoards:
    """Call it for a reader of Jira's boards, or None when there is no ``jira_default`` connection.

    The connection is looked up each time, so a change in the web applies at once.
    """

    def __init__(self, state: ConnectionsState) -> None:
        self._state = state

    def __call__(self) -> JiraBoards | None:
        access: JiraAccess | None = _access(self._state)
        return None if access is None else HttpJiraBoards(access)


class JiraConnectionTickets:
    """The same for a reader of Jira's tickets."""

    def __init__(self, state: ConnectionsState) -> None:
        self._state = state

    def __call__(self) -> JiraTickets | None:
        access: JiraAccess | None = _access(self._state)
        return None if access is None else HttpJiraTickets(access)
