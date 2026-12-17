"""``mfactory.sdk.Connection.get`` in a platform process: the connection from the configured stores.

The worker sets this resolver before it runs an agent's ``tools.py``, so the user's code reads the connections made in
Settings → Connections. Every call asks the stores again, so a connection changed in the web applies at once.
"""

from mfactory.sdk import connections as sdk
from mfactory.sdk.errors import ConnectionNotFoundError as SdkNotFound
from mfactory_connections.base import Connection, ConnectionNotFoundError, ConnectionsError
from mfactory_connections.service import ConnectionsState


class SdkConnections:
    """A ``mfactory.sdk`` resolver over the platform's connections."""

    def __init__(self, state: ConnectionsState) -> None:
        self._state = state

    def __call__(self, conn_id: str) -> sdk.Connection:
        service = self._state.service
        if service is None:
            raise ConnectionsError(f'cannot look up the connection "{conn_id}": {self._state.error or "no home"}')
        try:
            found: Connection = service.get(conn_id)
        except ConnectionNotFoundError as e:
            raise SdkNotFound(str(e)) from None
        record = found.to_record()
        return sdk.Connection(conn_id, found.conn_type, dict(record["values"]), found.description)
