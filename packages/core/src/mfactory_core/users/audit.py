"""The log of who changed users, teams, desks, tokens and connections: who, when, through what, and what changed.

``People``, ``Desks`` and the connections' routes write it, each row right after the change it tells of. What people do
to a job is in that job's own log (``jobs/activity.py``), and the budgets keep every value they had. A secret is never
in it: a row says that a password, or a field of a connection, changed, and not what it was or is.
"""

import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Literal, Protocol

import psycopg
from psycopg.types.json import Jsonb

from mfactory_core.db import DatabaseSchema
from mfactory_core.errors import DatabaseError, FactoryError
from mfactory_core.users.model import User

log = logging.getLogger("mfactory.audit")

AUDIT_TABLE: Final = "mfactory_audit"
PAGE: Final = 500
"""How many rows one answer gives."""
_URL_ENV: Final = "MFACTORY_DATABASE_URL"

type AuditVia = Literal["page", "mcp"]
"""The way in a change came through. ``page``: the API, which a script with a token may call too."""
type AuditAction = Literal[
    "user.add", "user.change", "user.password", "account.change", "token.add", "token.remove",
    "team.add", "team.change", "team.remove", "team.member.add", "team.member.change", "team.member.remove",
    "desk.add", "desk.change", "desk.remove", "connection.add", "connection.change", "connection.remove",
]  # fmt: skip


class AuditError(FactoryError):
    """The log cannot be written or read."""


class AuditNotAllowedError(AuditError):
    """Only an admin of the organization reads the log."""


@dataclass(frozen=True, slots=True)
class AuditEntry:
    id: int
    at: datetime
    username: str
    """Who did it, "" with sign-in off."""
    via: AuditVia
    action: AuditAction
    target: str
    """What was changed: a username, a team's slug, ``team/username``, a desk's name or a connection's id."""
    detail: Mapping[str, Any] = field(default_factory=dict)
    """What is new of it. A value that was another before is ``{"from": …, "to": …}``."""


@dataclass(frozen=True, slots=True)
class AuditPage:
    entries: tuple[AuditEntry, ...]
    """Newest first."""
    older: bool
    """Whether there are rows before these."""


class AuditStore(Protocol):
    """Keeps the log. Nothing in it is ever changed."""

    def add(
        self, username: str, via: AuditVia, action: AuditAction, target: str, detail: Mapping[str, Any]
    ) -> None: ...

    def newest(self, limit: int, before: int | None = None) -> list[AuditEntry]:
        """The newest rows, or the newest of those older than the row ``before``."""
        ...


class PostgresAuditStore:
    """In the platform's database, like the users: a connection is opened per call, and the table comes from Alembic."""

    def __init__(self, url: str) -> None:
        self._url: str = url
        self._schema: DatabaseSchema = DatabaseSchema(url)
        self._ready: bool = False

    @contextmanager
    def _db(self) -> Iterator[psycopg.Connection[Any]]:
        try:
            if not self._ready:
                self._schema.upgrade()
                self._ready = True
            with psycopg.connect(self._url, connect_timeout=5) as db:
                yield db
        except psycopg.OperationalError as e:
            raise AuditError(f"cannot reach the database ({_URL_ENV}): {str(e).strip().splitlines()[0]}") from None
        except DatabaseError as e:
            raise AuditError(str(e).splitlines()[0]) from None

    def add(self, username: str, via: AuditVia, action: AuditAction, target: str, detail: Mapping[str, Any]) -> None:
        with self._db() as db:
            db.execute(
                f"""INSERT INTO {AUDIT_TABLE} (org_id, username, via, action, target, detail)
                SELECT id, %s, %s, %s, %s, %s FROM mfactory_orgs ORDER BY id LIMIT 1""",
                (username, via, action, target, Jsonb(dict(detail))),
            )

    def newest(self, limit: int, before: int | None = None) -> list[AuditEntry]:
        with self._db() as db:
            rows = db.execute(
                f"""SELECT id, at, username, via, action, target, detail FROM {AUDIT_TABLE}
                WHERE %(before)s::bigint IS NULL OR id < %(before)s ORDER BY id DESC LIMIT %(limit)s""",
                {"before": before, "limit": limit},
            ).fetchall()
        return [AuditEntry(*row) for row in rows]


class AuditLog:
    def __init__(self, store: AuditStore | None = None) -> None:
        """``store`` is None without a database, and then nothing is kept."""
        self._store = store

    def record(
        self, by: User | None, action: AuditAction, target: str, detail: Mapping[str, Any], via: AuditVia = "page"
    ) -> None:
        """Write a change to the log. It is made already, so a log that cannot be written does not undo or repeat it:
        the process's own log keeps the line instead. ``by`` is None with sign-in off."""
        if self._store is None:
            return
        username: str = "" if by is None else by.username
        try:
            self._store.add(username, via, action, target, detail)
        except AuditError as e:
            log.error(
                "not in the audit log: %s of %r by %r via %s, %s: %s", action, target, username, via, dict(detail), e
            )

    def page(self, by: User | None, before: int | None = None) -> AuditPage:
        """The newest rows, or those before the row ``before``, for an admin of the organization, or anyone with
        sign-in off. Raises AuditError."""
        if by is not None and not by.org_admin:
            raise AuditNotAllowedError("only an admin of the organization may read the audit log")
        if self._store is None:
            raise AuditError(f"the audit log needs the platform database: set {_URL_ENV}")
        rows: list[AuditEntry] = self._store.newest(PAGE + 1, before)
        return AuditPage(tuple(rows[:PAGE]), len(rows) > PAGE)


def audit_log(env: Mapping[str, str]) -> AuditLog:
    url: str | None = env.get(_URL_ENV)
    return AuditLog(PostgresAuditStore(url) if url else None)


def changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    """What is not the same in ``after``, with what it was. Empty when nothing changed."""
    return {
        key: {"from": before.get(key), "to": value} for key, value in after.items() if before.get(key) != value
    }
