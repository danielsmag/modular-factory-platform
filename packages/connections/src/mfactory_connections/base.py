"""The connection base class: a named, typed set of credentials, as Airflow's connections are.

A connection type is a subclass with a ``conn_type`` and its ``fields``. Defining the subclass
registers it, so a new type is one new class in ``types/``::

    class PagerDutyConnection(Connection):
        conn_type = "pagerduty"
        label = "PagerDuty"
        fields = (Field("token", "API token", secret=True, required=True),)

        def test(self, http: HttpGet) -> TestResult:
            headers = {"Authorization": f"Token token={self.value('token')}"}
            return http_test(http, "https://api.pagerduty.com/users/me", headers)

Secret fields are never shown: ``public()`` masks them, and the web only ever receives that.
"""

import json
import re
import urllib.error
import urllib.request
from abc import ABC
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Final, Self

from mfactory_core.errors import FactoryError

CONN_ID: Final = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
MASK: Final = "***"
TIMEOUT_SECONDS: Final = 10.0


class ConnectionsError(FactoryError):
    """A connection is wrong, missing, or cannot be stored."""


class ConnectionNotFoundError(ConnectionsError):
    """No store has a connection with that id."""


@dataclass(frozen=True, slots=True)
class Field:
    name: str
    label: str
    secret: bool = False
    required: bool = False
    default: str = ""
    help: str = ""
    multiline: bool = False
    """Several lines, as a private key: the web shows a text area."""


@dataclass(frozen=True, slots=True)
class TestResult:
    ok: bool
    message: str


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    body: bytes


type HttpGet = Callable[[str, Mapping[str, str], bytes | None], HttpResponse]
"""Sends one request (a POST when there is a body) and returns the response. Tests pass a fake."""


def urllib_http(url: str, headers: Mapping[str, str], body: bytes | None) -> HttpResponse:
    """The ``HttpGet`` the app uses: ``urllib``, a time limit, any status returned rather than raised."""
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST" if body else "GET")  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            return HttpResponse(response.status, response.read())
    except urllib.error.HTTPError as e:
        return HttpResponse(e.code, e.read())


def http_test(http: HttpGet, url: str, headers: Mapping[str, str], body: bytes | None = None) -> TestResult:
    """A test that passes when ``url`` answers 2xx with these credentials."""
    try:
        response: HttpResponse = http(url, {"User-Agent": "mfactory-platform", **headers}, body)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return TestResult(False, f"could not reach {url}: {getattr(e, 'reason', e)}")
    if 200 <= response.status < 300:
        return TestResult(True, f"{url} answered {response.status}")
    return TestResult(False, f"{url} answered {response.status}")


CONNECTION_TYPES: dict[str, type[Connection]] = {}
"""Every connection type, by ``conn_type``. A subclass that sets ``conn_type`` adds itself."""


class Connection(ABC):
    """One connection: an id, a type, and the values of that type's fields."""

    conn_type: ClassVar[str]
    label: ClassVar[str]
    fields: ClassVar[tuple[Field, ...]] = ()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "conn_type" in cls.__dict__:
            if cls.conn_type in CONNECTION_TYPES:
                raise TypeError(f'connection type "{cls.conn_type}" is defined twice')
            CONNECTION_TYPES[cls.conn_type] = cls

    def __init__(self, conn_id: str, values: Mapping[str, str], *, description: str = "") -> None:
        if not CONN_ID.fullmatch(conn_id):
            raise ConnectionsError(
                f'"{conn_id}" is not a connection id: lowercase letters, digits, _ and -, up to 63 characters'
            )
        known: dict[str, Field] = {f.name: f for f in self.fields}
        unknown: list[str] = sorted(set(values) - set(known))
        if unknown:
            raise ConnectionsError(
                f"{conn_id}: {', '.join(unknown)} is not a field of the {self.conn_type} connection. "
                f"Fields: {', '.join(known)}"
            )
        self.conn_id = conn_id
        self.description = description
        self._values: dict[str, str] = {f.name: str(values.get(f.name) or f.default) for f in self.fields}
        missing: list[str] = [f.name for f in self.fields if f.required and not self._values[f.name]]
        if missing:
            raise ConnectionsError(f"{conn_id}: the {self.conn_type} connection needs {', '.join(missing)}")

    def value(self, name: str) -> str:
        return self._values[name]

    def public(self) -> dict[str, Any]:
        """The connection as the web and the CLI show it: every secret value masked."""
        return {
            "conn_id": self.conn_id,
            "conn_type": self.conn_type,
            "description": self.description,
            "values": {
                f.name: (MASK if f.secret and self._values[f.name] else self._values[f.name]) for f in self.fields
            },
        }

    def to_record(self) -> dict[str, Any]:
        """Everything a store keeps, secrets included. Only stores call this."""
        return {"conn_type": self.conn_type, "description": self.description, "values": dict(self._values)}

    @classmethod
    def from_record(cls, conn_id: str, record: Mapping[str, Any]) -> Connection:
        """A connection of the type the record names. Raises when the type is unknown."""
        conn_type: object = record.get("conn_type")
        kind: type[Connection] | None = CONNECTION_TYPES.get(str(conn_type))
        if kind is None:
            raise ConnectionsError(
                f'{conn_id}: "{conn_type}" is not a connection type. Types: {", ".join(sorted(CONNECTION_TYPES))}'
            )
        values: object = record.get("values", {})
        return kind(conn_id, values if isinstance(values, dict) else {}, description=str(record.get("description", "")))

    def with_values(self, values: Mapping[str, str]) -> Self:
        """A copy with some values changed. A masked value (``***``) keeps the old one, so the web can edit safely."""
        kept: dict[str, str] = {k: v for k, v in values.items() if v != MASK}
        return type(self)(self.conn_id, self._values | kept, description=self.description)

    def changed_from(self, old: Connection) -> list[str]:
        """The names of what is not as in ``old``, for the audit log. Never the values: some are secret."""
        names: list[str] = [f.name for f in self.fields if self._values[f.name] != old._values.get(f.name)]
        return [*names, *(["description"] if self.description != old.description else [])]

    def test(self, http: HttpGet) -> TestResult:
        """Check the credentials work. A type without a check says so."""
        return TestResult(False, f"a {self.conn_type} connection has no test")

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.conn_id!r})"  # never the values


def describe_types() -> list[dict[str, Any]]:
    """Every type and its fields, for the web's form."""
    return [
        {
            "conn_type": kind.conn_type,
            "label": kind.label,
            "fields": [
                {
                    "name": f.name,
                    "label": f.label,
                    "secret": f.secret,
                    "required": f.required,
                    "default": f.default,
                    "help": f.help,
                    "multiline": f.multiline,
                }
                for f in kind.fields
            ],
        }
        for kind in sorted(CONNECTION_TYPES.values(), key=lambda k: k.conn_type)
    ]


def json_body(data: Mapping[str, Any]) -> bytes:
    return json.dumps(data).encode()
