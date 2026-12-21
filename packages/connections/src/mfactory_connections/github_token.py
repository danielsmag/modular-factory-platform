"""The token for a repository from its GitHub connection, whichever type it is.

The connection is the repository's bundle's ``github`` role when it has one, else ``github_default``. The API and
the scheduler read GitHub with it, so both resolve the connection the same way: a ``github`` connection is a token
for every repository, and a ``github_app`` connection gives the installation token of the repository's owner.
A bundle that names a connection which is missing, or that cannot give a token, is refused: the repository is never
read with ``github_default`` instead.
"""

import time
from collections.abc import Callable
from typing import Final

from mfactory_connections.base import ConnectionsError, HttpGet, urllib_http
from mfactory_connections.github_app import GitHubAppTokens
from mfactory_connections.service import ConnectionsState
from mfactory_connections.types import GitHubAppConnection, GitHubConnection
from mfactory_core.github import GitHubError, Token

GITHUB_CONNECTION: Final = "github_default"


class GitHubConnectionTokens:
    """Call it with a repository. The connection is looked up each time, so a change in the web applies at once.

    ``conn_id_for`` gives the connection id the repository's bundle names for GitHub, or None when it is in no bundle
    or its bundle names none: then ``github_default`` is used, and may be missing.
    """

    def __init__(
        self,
        state: ConnectionsState,
        *,
        conn_id_for: Callable[[str], str | None] = lambda repo: None,
        http: HttpGet = urllib_http,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._state = state
        self._conn_id_for = conn_id_for
        self._http = http
        self._clock = clock
        self._apps: dict[tuple[str, str, str], GitHubAppTokens] = {}

    def __call__(self, repo: str) -> Token | None:
        """The token, or None: no service, no such connection, or a store that is down (use the environment).

        Raises GitHubError when the App has no token for ``repo``, saying why, and when the repository's bundle names a
        connection that does not give one.
        """
        named: str | None = self._conn_id_for(repo)
        if self._state.service is None:
            if named is not None:
                raise GitHubError(f'{repo}: cannot look up the connection "{named}": {self._state.error or "no home"}')
            return None
        try:
            found = self._state.service.find(named or GITHUB_CONNECTION)
        except ConnectionsError as e:
            if named is not None:
                raise GitHubError(f'{repo}: cannot look up the connection "{named}": {e}') from None
            return None
        if found is None:
            if named is not None:
                raise GitHubError(f'{repo}: its bundle names the connection "{named}", which does not exist')
            return None
        connection = found.connection
        if isinstance(connection, GitHubConnection):
            return Token(connection.token, "connection")
        if isinstance(connection, GitHubAppConnection):
            return Token(self._tokens(connection).token(repo), "app")
        if named is not None:
            raise GitHubError(f'{repo}: the connection "{named}" is a {connection.conn_type} one, not a GitHub one')
        return None

    def _tokens(self, connection: GitHubAppConnection) -> GitHubAppTokens:
        """The tokens of one App, kept so they are not asked for again. A changed connection is another key."""
        key: tuple[str, str, str] = (connection.app_id, connection.private_key, connection.api_url)
        if key not in self._apps:
            self._apps[key] = GitHubAppTokens(*key, http=self._http, clock=self._clock)
        return self._apps[key]
