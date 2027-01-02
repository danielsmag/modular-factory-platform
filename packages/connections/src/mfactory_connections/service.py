"""All connections, across the configured stores: look one up, list them, save, delete, test.

Stores are asked in the order ``[connections] stores`` gives, and the first that has an id wins, as
in Airflow (environment variables, then a secrets manager, then the database). The rest of the
platform asks this service for a connection and never a store directly.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from mfactory_connections.base import (
    Connection,
    ConnectionNotFoundError,
    ConnectionsError,
    HttpGet,
    TestResult,
    urllib_http,
)
from mfactory_connections.stores import STORE_KINDS, ConnectionStore, ReadOnlyStoreError, StoreContext
from mfactory_core.home import ConnectionsSettings, HomeError, load_platform_settings


@dataclass(frozen=True, slots=True)
class Listed:
    connection: Connection
    store: str
    """The kind of the store it comes from: the first in lookup order that has it."""


@dataclass(frozen=True, slots=True)
class ConnectionsState:
    """The service, or why there is none: no home repository, or a store that cannot start."""

    service: Connections | None
    error: str | None = None

    def rows(self) -> list[dict[str, str]]:
        """The saved connections without their values. Raises ConnectionsError when they cannot be read."""
        if self.service is None:
            raise ConnectionsError(self.error or "connections are not set up")
        return [
            {
                "conn_id": item.connection.conn_id,
                "conn_type": item.connection.conn_type,
                "store": item.store,
                "description": item.connection.description,
            }
            for item in self.service.list()
        ]


class Connections:
    def __init__(self, stores: Mapping[str, ConnectionStore], default: str) -> None:
        if default not in stores:
            raise ConnectionsError(f'[connections] default = "{default}" is not one of the stores: {", ".join(stores)}')
        self._stores = dict(stores)
        self._default = default

    @property
    def stores(self) -> list[tuple[str, str, bool]]:
        """Each store's kind, label and whether it can be written, in lookup order."""
        return [(kind, store.label, store.writable) for kind, store in self._stores.items()]

    @property
    def default(self) -> str:
        return self._default

    def find(self, conn_id: str) -> Listed | None:
        for kind, store in self._stores.items():
            found: Connection | None = store.get(conn_id)
            if found is not None:
                return Listed(found, kind)
        return None

    def get(self, conn_id: str) -> Connection:
        found: Listed | None = self.find(conn_id)
        if found is None:
            raise ConnectionNotFoundError(f'no connection "{conn_id}" in {", ".join(self._stores)}')
        return found.connection

    def list(self) -> list[Listed]:
        """Every connection once, from the first store that has it, by id."""
        seen: dict[str, Listed] = {}
        for kind, store in self._stores.items():
            for connection in store.list():
                seen.setdefault(connection.conn_id, Listed(connection, kind))
        return [seen[conn_id] for conn_id in sorted(seen)]

    def save(self, connection: Connection, store: str | None = None) -> str:
        """Save in ``store`` (default: ``[connections] default``) and return its kind."""
        kind: str = store or self._default
        self._store(kind).save(connection)
        return kind

    def delete(self, conn_id: str, store: str | None = None) -> str:
        """Delete from ``store``, or from the first writable store that has it. Return its kind."""
        kinds: list[str] = [store] if store else [k for k, s in self._stores.items() if s.writable]
        for kind in kinds:
            if self._store(kind).delete(conn_id):
                return kind
        found: Listed | None = self.find(conn_id)
        if found is not None and not self._stores[found.store].writable:
            raise ReadOnlyStoreError(f"{conn_id} comes from {self._stores[found.store].label}, which is read-only")
        raise ConnectionNotFoundError(f'no connection "{conn_id}" in {", ".join(kinds)}')

    def test(self, conn_id: str, http: HttpGet = urllib_http) -> TestResult:
        return self.get(conn_id).test(http)

    def _store(self, kind: str) -> ConnectionStore:
        if kind not in self._stores:
            raise ConnectionsError(f'"{kind}" is not one of the stores: {", ".join(self._stores)}')
        store: ConnectionStore = self._stores[kind]
        if not store.writable:
            raise ReadOnlyStoreError(f"{store.label} is read-only: set the variable instead")
        return store


def connections_state(home: Path | None, env: Mapping[str, str]) -> ConnectionsState:
    """The home's connections, or why there are none. A store that cannot start never stops the API or the scheduler."""
    if home is None:
        return ConnectionsState(None, "Connections live in a home repository: set MFACTORY_HOME")
    try:
        return ConnectionsState(build_connections(load_platform_settings(home, env).connections, env))
    except (ConnectionsError, HomeError) as e:
        return ConnectionsState(None, str(e))


def build_connections(settings: ConnectionsSettings, env: Mapping[str, str]) -> Connections:
    """The service as ``platform.toml`` describes it. Raises ConnectionsError naming an unknown or broken store."""
    context = StoreContext(env, {"aws_region": settings.aws_region, "aws_prefix": settings.aws_prefix})
    stores: dict[str, ConnectionStore] = {}
    for kind in settings.stores:
        if kind not in STORE_KINDS:
            raise ConnectionsError(f'[connections] stores names "{kind}". Stores: {", ".join(sorted(STORE_KINDS))}')
        stores[kind] = STORE_KINDS[kind].from_context(context)
    return Connections(stores, settings.default)
