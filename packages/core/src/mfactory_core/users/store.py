"""Where users and their sign-ins are kept: PostgreSQL, the platform database.

A session is named by the SHA-256 of its token, so reading the database gives nobody a way in.
"""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Protocol

import psycopg

from mfactory_core.db import DatabaseSchema
from mfactory_core.errors import DatabaseError
from mfactory_core.users.model import User, UserStoreError

_URL_ENV: Final = "MFACTORY_DATABASE_URL"
_USER: Final = "u.id, u.username, u.name, u.org_admin, u.active"


class UserStore(Protocol):
    def count(self) -> int: ...

    def create(self, username: str, name: str, password_hash: str, *, org_admin: bool = False) -> User | None:
        """Add a user to the organization. None when the username is taken."""
        ...

    def credentials(self, username: str) -> tuple[User, str] | None:
        """The user of that name and the hash of their password."""
        ...

    def add_session(self, token_hash: str, user_id: int, expires_at: datetime) -> None:
        """Keep a sign-in. Sessions that have run out are removed on the way."""
        ...

    def session_user(self, token_hash: str, now: datetime) -> User | None:
        """Who the session is, while it has not run out and the user is active."""
        ...

    def drop_session(self, token_hash: str) -> None: ...


@dataclass(frozen=True, slots=True)
class UserStoreState:
    """The store, or why there is none."""

    store: UserStore | None
    error: str | None = None


def user_store_state(env: Mapping[str, str]) -> UserStoreState:
    url: str | None = env.get(_URL_ENV)
    if not url:
        return UserStoreState(None, f"users need the platform database: set {_URL_ENV}")
    return UserStoreState(PostgresUserStore(url))


class PostgresUserStore:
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
            raise UserStoreError(f"cannot reach the database ({_URL_ENV}): {str(e).strip().splitlines()[0]}") from None
        except DatabaseError as e:
            raise UserStoreError(str(e).splitlines()[0]) from None

    def count(self) -> int:
        with self._db() as db:
            row = db.execute("SELECT count(*) FROM mfactory_users").fetchone()
        return int(row[0]) if row else 0

    def create(self, username: str, name: str, password_hash: str, *, org_admin: bool = False) -> User | None:
        with self._db() as db:
            row = db.execute(
                """
                INSERT INTO mfactory_users AS u (org_id, username, name, password_hash, org_admin)
                SELECT id, %s, %s, %s, %s FROM mfactory_orgs ORDER BY id LIMIT 1
                ON CONFLICT (username) DO NOTHING
                RETURNING """
                + _USER,
                (username, name, password_hash, org_admin),
            ).fetchone()
        return User(*row) if row else None

    def credentials(self, username: str) -> tuple[User, str] | None:
        with self._db() as db:
            row = db.execute(
                f"SELECT {_USER}, u.password_hash FROM mfactory_users u WHERE u.username = %s", (username,)
            ).fetchone()
        return (User(*row[:-1]), row[-1]) if row else None

    def add_session(self, token_hash: str, user_id: int, expires_at: datetime) -> None:
        with self._db() as db:
            db.execute("DELETE FROM mfactory_sessions WHERE expires_at < now()")
            db.execute(
                "INSERT INTO mfactory_sessions (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
                (token_hash, user_id, expires_at),
            )

    def session_user(self, token_hash: str, now: datetime) -> User | None:
        with self._db() as db:
            row = db.execute(
                f"""
                SELECT {_USER} FROM mfactory_sessions s JOIN mfactory_users u ON u.id = s.user_id
                WHERE s.token_hash = %s AND s.expires_at > %s AND u.active
                """,
                (token_hash, now),
            ).fetchone()
        return User(*row) if row else None

    def drop_session(self, token_hash: str) -> None:
        with self._db() as db:
            db.execute("DELETE FROM mfactory_sessions WHERE token_hash = %s", (token_hash,))
