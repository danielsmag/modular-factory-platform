"""The Jira boards reader for the ``jira_default`` connection."""

from typing import Final

from mfactory_connections.base import ConnectionsError
from mfactory_connections.service import ConnectionsState
from mfactory_connections.types import JiraConnection
from mfactory_core.jira import HttpJiraBoards, JiraAccess, JiraBoards

JIRA_CONNECTION: Final = "jira_default"


class JiraConnectionBoards:
    """Call it for a reader of Jira, or None when there is no ``jira_default`` connection.

    The connection is looked up each time, so a change in the web applies at once.
    """

    def __init__(self, state: ConnectionsState) -> None:
        self._state = state

    def __call__(self) -> JiraBoards | None:
        if self._state.service is None:
            return None
        try:
            found = self._state.service.find(JIRA_CONNECTION)
        except ConnectionsError:
            return None
        if found is None or not isinstance(found.connection, JiraConnection):
            return None
        connection: JiraConnection = found.connection
        return HttpJiraBoards(JiraAccess(connection.value("url"), connection.value("email"), connection.value("token")))
