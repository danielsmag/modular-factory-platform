"""Connections from environment variables, read-only, as Airflow's ``AIRFLOW_CONN_<ID>``.

``MFACTORY_CONN_GITHUB_DEFAULT='{"conn_type": "github", "token": "..."}'`` is the connection
``github_default``. Every key but ``conn_type`` and ``description`` is a field value. Listed first in
``[connections] stores``, it overrides the other stores, which suits CI and containers.
"""

import json
from collections.abc import Mapping
from typing import Any, ClassVar, Final, Self

from mfactory_connections.base import Connection, ConnectionsError
from mfactory_connections.stores.base import ConnectionStore, StoreContext

PREFIX: Final = "MFACTORY_CONN_"


def variable(conn_id: str) -> str:
    return PREFIX + conn_id.upper().replace("-", "_")


class EnvStore(ConnectionStore):
    kind: ClassVar[str] = "env"
    label: ClassVar[str] = "Environment variables"
    writable: ClassVar[bool] = False

    def __init__(self, env: Mapping[str, str]) -> None:
        self._env = env

    @classmethod
    def from_context(cls, context: StoreContext) -> Self:
        return cls(context.env)

    def get(self, conn_id: str) -> Connection | None:
        text: str | None = self._env.get(variable(conn_id))
        return None if text is None else _parse(conn_id, text, variable(conn_id))

    def list(self) -> list[Connection]:
        names = sorted(name for name in self._env if name.startswith(PREFIX))
        return [_parse(name[len(PREFIX) :].lower(), self._env[name], name) for name in names]


def _parse(conn_id: str, text: str, name: str) -> Connection:
    try:
        data: Any = json.loads(text)
    except json.JSONDecodeError as e:
        raise ConnectionsError(f"{name} is not JSON: {e}") from e
    if not isinstance(data, dict):
        raise ConnectionsError(f'{name} must be a JSON object, as {{"conn_type": "github", "token": "..."}}')
    values: dict[str, str] = {k: str(v) for k, v in data.items() if k not in ("conn_type", "description")}
    return Connection.from_record(
        conn_id, {"conn_type": data.get("conn_type"), "description": data.get("description", ""), "values": values}
    )
