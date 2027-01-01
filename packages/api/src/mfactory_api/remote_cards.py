"""The cards of remote agents, for their pages: who answers at each ``a2a`` connection."""

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Final

from mfactory_connections import ConnectionsError, ConnectionsState
from mfactory_connections.a2a import A2AClient, RemoteAgent, RemoteAgentError
from mfactory_core.endpoint import Endpoint, EndpointError, endpoint

KEEP_SECONDS: Final = 300.0
"""An open page asks every few seconds: the agent is asked at most this often."""


class RemoteCards:
    def __init__(
        self, connections: ConnectionsState, client: A2AClient, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._connections = connections
        self._client = client
        self._clock = clock
        self._kept: dict[str, tuple[float, dict[str, Any]]] = {}
        self._lock = threading.Lock()

    def read(self, conn_id: str) -> dict[str, Any]:
        """The card behind the connection, or in ``error`` why it cannot be read, and when that was."""
        with self._lock:
            kept: tuple[float, dict[str, Any]] | None = self._kept.get(conn_id)
        if kept is not None and self._clock() - kept[0] < KEEP_SECONDS:
            return kept[1]
        found: dict[str, Any] = self._ask(conn_id) | {"read_at": datetime.now(UTC).isoformat()}
        with self._lock:
            self._kept[conn_id] = (self._clock(), found)
        return found

    def _ask(self, conn_id: str) -> dict[str, Any]:
        try:
            if self._connections.service is None:
                raise ConnectionsError(self._connections.error or "connections are not set up")
            connection = self._connections.service.get(conn_id)
            if connection.conn_type != "a2a":
                raise ConnectionsError(f'the connection "{conn_id}" is of type {connection.conn_type}, not a2a')
            at: Endpoint = endpoint(conn_id, connection.to_record()["values"])
            agent: RemoteAgent = self._client.card(at.url, at.headers)
        except (ConnectionsError, EndpointError, RemoteAgentError) as e:
            return {"error": str(e)}
        return {
            "error": None,
            "name": agent.name,
            "version": agent.version,
            "url": agent.url,
            "speaks": f"{agent.binding} {agent.protocol}",
            "skills": list(agent.skills),
        }
