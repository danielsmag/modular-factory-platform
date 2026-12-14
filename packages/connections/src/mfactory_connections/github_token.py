"""The token for a repository from the ``github_default`` connection, whichever type it is.

The API and the scheduler read GitHub with it, so both resolve the connection the same way: a ``github``
connection is a token for every repository, and a ``github_app`` connection gives the installation token
of the repository's owner.
"""

import time
from collections.abc import Callable
from typing import Final

from mfactory_connections.base import ConnectionsError, HttpGet, urllib_http
from mfactory_connections.github_app import GitHubAppTokens
from mfactory_connections.service import ConnectionsState
from mfactory_connections.types import GitHubAppConnection, GitHubConnection
from mfactory_core.github import Token

GITHUB_CONNECTION: Final = "github_default"


class GitHubConnectionTokens:
    """Call it with a repository. The connection is looked up each time, so a change in the web applies at once."""

    def __init__(
        self, state: ConnectionsState, *, http: HttpGet = urllib_http, clock: Callable[[], float] = time.time
    ) -> None:
        self._state = state
        self._http = http
        self._clock = clock
        self._app: tuple[tuple[str, str, str], GitHubAppTokens] | None = None

    def __call__(self, repo: str) -> Token | None:
        """The token, or None: no service, no such connection, or a store that is down (use the environment).

        Raises GitHubError when the App has no token for ``repo``, saying why.
        """
        if self._state.service is None:
            return None
        try:
            found = self._state.service.find(GITHUB_CONNECTION)
        except ConnectionsError:
            return None
        if found is None:
            return None
        connection = found.connection
        if isinstance(connection, GitHubConnection):
            return Token(connection.token, "connection")
        if isinstance(connection, GitHubAppConnection):
            return Token(self._tokens(connection).token(repo), "app")
        return None

    def _tokens(self, connection: GitHubAppConnection) -> GitHubAppTokens:
        """The App's tokens, kept while the connection is unchanged so they are not asked for again."""
        key: tuple[str, str, str] = (connection.app_id, connection.private_key, connection.api_url)
        if self._app is None or self._app[0] != key:
            self._app = (key, GitHubAppTokens(*key, http=self._http, clock=self._clock))
        return self._app[1]
