"""Connections for your own code, as ``airflow.sdk.Connection.get`` is in Airflow 3.

A connection is made in the web (Settings → Connections) and read by id from an agent's ``tools.py``::

    from mfactory.sdk import Connection

    def lookup_ticket(ticket_id: str) -> str:
        \"\"\"Read a ticket from Jira.\"\"\"
        jira = Connection.get("jira_default")
        token = jira.value("token")
        ...

``Connection.get`` asks the platform when it runs your code (the worker, in a job). Elsewhere, as in
``mfactory-cli eval`` or your own tests, it reads the environment variable ``MFACTORY_CONN_<ID>``: the same JSON
the platform's environment store reads, ``{"conn_type": "jira", "token": "..."}``.

Call it inside a tool, when the tool runs, and not at the top of a file: pipe and project files are read in a
process that has no connections.
"""

import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Final, Self

from mfactory.sdk.errors import ConnectionNotFoundError

PREFIX: Final = "MFACTORY_CONN_"

type Resolver = Callable[[str], "Connection"]
"""Returns the connection with an id, or raises ``ConnectionNotFoundError``."""

_resolver: Resolver | None = None
"""Set by the platform process that runs user code. A module global, because user code calls ``Connection.get`` with
nothing to pass it, as in Airflow."""


def variable(conn_id: str) -> str:
    """The environment variable that holds connection ``conn_id``: ``MFACTORY_CONN_JIRA_DEFAULT``."""
    return PREFIX + conn_id.upper().replace("-", "_")


@dataclass(frozen=True, slots=True)
class Connection:
    """A connection's id, type and field values, secrets included."""

    conn_id: str
    conn_type: str
    values: Mapping[str, str] = field(default_factory=dict)
    description: str = ""

    def value(self, name: str) -> str:
        """The value of field ``name``. Raises KeyError, naming the fields there are."""
        try:
            return self.values[name]
        except KeyError:
            fields: str = ", ".join(self.values) or "none"
            raise KeyError(f'{self.conn_id} has no field "{name}". Fields: {fields}') from None

    @classmethod
    def get(cls, conn_id: str) -> Self:
        """The connection with this id. Raises ConnectionNotFoundError."""
        if _resolver is not None:
            found: Connection = _resolver(conn_id)
            return cls(found.conn_id, found.conn_type, dict(found.values), found.description)
        return cls._from_env(conn_id, os.environ)

    @classmethod
    def _from_env(cls, conn_id: str, env: Mapping[str, str]) -> Self:
        name: str = variable(conn_id)
        text: str | None = env.get(name)
        if text is None:
            raise ConnectionNotFoundError(f'no connection "{conn_id}": set {name}, or run this on the platform')
        try:
            data: object = json.loads(text)
        except json.JSONDecodeError as e:
            raise ConnectionNotFoundError(f"{name} is not JSON: {e}") from e
        if not isinstance(data, dict) or not data.get("conn_type"):
            raise ConnectionNotFoundError(f'{name} must be a JSON object with a conn_type, as {{"conn_type": "http"}}')
        values: dict[str, str] = {str(k): str(v) for k, v in data.items() if k not in ("conn_type", "description")}
        return cls(conn_id, str(data["conn_type"]), values, str(data.get("description", "")))


def use_resolver(resolver: Resolver | None) -> None:
    """For the platform only: where ``Connection.get`` finds connections in this process. None: the environment."""
    global _resolver
    _resolver = resolver
