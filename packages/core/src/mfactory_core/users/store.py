"""Where users and their sign-ins are kept: PostgreSQL, the platform database.

A session is named by the SHA-256 of its token, so reading the database gives nobody a way in.
"""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Final, Protocol

import psycopg

from mfactory_core.db import DatabaseSchema
from mfactory_core.errors import DatabaseError
from mfactory_core.users.model import ApiToken, Desk, Member, Provider, Team, User, UserStoreError

_URL_ENV: Final = "MFACTORY_DATABASE_URL"
_USER: Final = "u.id, u.username, u.name, u.org_admin, u.active"
_TOKEN: Final = "id, name, created_at, last_used_at, expires_at"
_DESKS: Final = """
    SELECT d.id, d.name, d.made_by,
        ARRAY(SELECT p.project FROM mfactory_desk_projects p WHERE p.desk_id = d.id ORDER BY p.project),
        ARRAY(SELECT t.slug FROM mfactory_desk_teams dt JOIN mfactory_teams t ON t.id = dt.team_id
              WHERE dt.desk_id = d.id ORDER BY t.slug),
        ARRAY(SELECT u.username FROM mfactory_desk_users du JOIN mfactory_users u ON u.id = du.user_id
              WHERE du.desk_id = d.id ORDER BY u.username)
    FROM mfactory_desks d ORDER BY d.name
"""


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

    def end_sessions(self, user_id: int, keep: str | None = None) -> None:
        """Sign the user out everywhere, but for the session ``keep`` names."""
        ...

    def add_token(self, user_id: int, name: str, token_hash: str, expires_at: datetime | None) -> ApiToken: ...

    def tokens(self, user_id: int) -> list[ApiToken]:
        """The user's API tokens, the oldest first, with those that have run out."""
        ...

    def drop_token(self, user_id: int, token_id: int) -> bool:
        """Remove the user's token. False when they have no such token."""
        ...

    def token_user(self, token_hash: str, now: datetime) -> User | None:
        """Whose API token it is, while it has not run out and the user is active. Notes that it was used."""
        ...

    def users(self) -> list[User]: ...

    def update_user(self, user: User) -> None:
        """Keep the name, ``org_admin`` and ``active`` of ``user``."""
        ...

    def set_password(self, user_id: int, password_hash: str) -> None: ...

    def teams(self) -> list[Team]: ...

    def create_team(self, slug: str, name: str) -> Team | None:
        """Add a team to the organization. None when the slug is taken."""
        ...

    def describe_team(self, team_id: int, does: str) -> None:
        """Keep what the team does."""
        ...

    def delete_team(self, team_id: int) -> None: ...

    def members(self, team_id: int) -> list[Member]: ...

    def memberships(self, user_id: int) -> dict[str, bool]:
        """The slug of each team the user is in, and whether they are its admin."""
        ...

    def set_member(self, team_id: int, user_id: int, *, admin: bool) -> None:
        """Add the user to the team, or change whether they are its admin."""
        ...

    def remove_member(self, team_id: int, user_id: int) -> None: ...

    def desks(self) -> list[Desk]:
        """Every job desk, by name."""
        ...

    def create_desk(self, desk: Desk) -> Desk | None:
        """Add the desk, whose id is not read. None when the name is taken."""
        ...

    def update_desk(self, desk: Desk) -> bool:
        """Keep the name, projects, teams and users of ``desk``. False when another desk has the name."""
        ...

    def delete_desk(self, desk_id: int) -> None: ...

    def desk_projects(self, user_id: int) -> set[str]:
        """The projects of the desks the user is on, by name or through a team."""
        ...

    def accounts(self, user_id: int) -> dict[Provider, str]: ...

    def account_user(self, provider: Provider, account: str) -> User | None:
        """The active user who linked this tracker account, or None."""
        ...

    def set_account(self, user_id: int, provider: Provider, account: str) -> bool:
        """Link the account, or with "" unlink it. False when another user has that account."""
        ...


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

    def end_sessions(self, user_id: int, keep: str | None = None) -> None:
        with self._db() as db:
            db.execute(
                "DELETE FROM mfactory_sessions WHERE user_id = %s AND token_hash IS DISTINCT FROM %s", (user_id, keep)
            )

    def add_token(self, user_id: int, name: str, token_hash: str, expires_at: datetime | None) -> ApiToken:
        with self._db() as db:
            row = db.execute(
                f"""
                INSERT INTO mfactory_api_tokens (user_id, name, token_hash, expires_at) VALUES (%s, %s, %s, %s)
                RETURNING {_TOKEN}
                """,
                (user_id, name, token_hash, expires_at),
            ).fetchone()
        assert row is not None  # INSERT ... RETURNING gives a row
        return ApiToken(*row)

    def tokens(self, user_id: int) -> list[ApiToken]:
        with self._db() as db:
            rows = db.execute(
                f"SELECT {_TOKEN} FROM mfactory_api_tokens WHERE user_id = %s ORDER BY id", (user_id,)
            ).fetchall()
        return [ApiToken(*row) for row in rows]

    def drop_token(self, user_id: int, token_id: int) -> bool:
        with self._db() as db:
            done = db.execute("DELETE FROM mfactory_api_tokens WHERE user_id = %s AND id = %s", (user_id, token_id))
        return done.rowcount > 0

    def token_user(self, token_hash: str, now: datetime) -> User | None:
        with self._db() as db:
            row = db.execute(
                f"""
                UPDATE mfactory_api_tokens t SET last_used_at = now() FROM mfactory_users u
                WHERE t.token_hash = %s AND (t.expires_at IS NULL OR t.expires_at > %s)
                    AND u.id = t.user_id AND u.active
                RETURNING {_USER}
                """,
                (token_hash, now),
            ).fetchone()
        return User(*row) if row else None

    def users(self) -> list[User]:
        with self._db() as db:
            rows = db.execute(f"SELECT {_USER} FROM mfactory_users u ORDER BY u.username").fetchall()
        return [User(*row) for row in rows]

    def update_user(self, user: User) -> None:
        with self._db() as db:
            db.execute(
                "UPDATE mfactory_users SET name = %s, org_admin = %s, active = %s WHERE id = %s",
                (user.name, user.org_admin, user.active, user.id),
            )

    def set_password(self, user_id: int, password_hash: str) -> None:
        with self._db() as db:
            db.execute("UPDATE mfactory_users SET password_hash = %s WHERE id = %s", (password_hash, user_id))

    def teams(self) -> list[Team]:
        with self._db() as db:
            rows = db.execute("SELECT id, slug, name, does FROM mfactory_teams ORDER BY slug").fetchall()
        return [Team(*row) for row in rows]

    def create_team(self, slug: str, name: str) -> Team | None:
        with self._db() as db:
            row = db.execute(
                """
                INSERT INTO mfactory_teams (org_id, slug, name) SELECT id, %s, %s FROM mfactory_orgs ORDER BY id LIMIT 1
                ON CONFLICT (org_id, slug) DO NOTHING
                RETURNING id, slug, name
                """,
                (slug, name),
            ).fetchone()
        return Team(*row) if row else None

    def describe_team(self, team_id: int, does: str) -> None:
        with self._db() as db:
            db.execute("UPDATE mfactory_teams SET does = %s WHERE id = %s", (does, team_id))

    def delete_team(self, team_id: int) -> None:
        with self._db() as db:
            db.execute("DELETE FROM mfactory_teams WHERE id = %s", (team_id,))

    def members(self, team_id: int) -> list[Member]:
        with self._db() as db:
            rows = db.execute(
                f"""
                SELECT {_USER}, m.admin FROM mfactory_team_members m JOIN mfactory_users u ON u.id = m.user_id
                WHERE m.team_id = %s ORDER BY u.username
                """,
                (team_id,),
            ).fetchall()
        return [Member(User(*row[:-1]), row[-1]) for row in rows]

    def memberships(self, user_id: int) -> dict[str, bool]:
        with self._db() as db:
            rows = db.execute(
                """
                SELECT t.slug, m.admin FROM mfactory_team_members m JOIN mfactory_teams t ON t.id = m.team_id
                WHERE m.user_id = %s ORDER BY t.slug
                """,
                (user_id,),
            ).fetchall()
        return {slug: admin for slug, admin in rows}

    def set_member(self, team_id: int, user_id: int, *, admin: bool) -> None:
        with self._db() as db:
            db.execute(
                """
                INSERT INTO mfactory_team_members (team_id, user_id, admin) VALUES (%s, %s, %s)
                ON CONFLICT (team_id, user_id) DO UPDATE SET admin = excluded.admin
                """,
                (team_id, user_id, admin),
            )

    def remove_member(self, team_id: int, user_id: int) -> None:
        with self._db() as db:
            db.execute("DELETE FROM mfactory_team_members WHERE team_id = %s AND user_id = %s", (team_id, user_id))

    def desks(self) -> list[Desk]:
        with self._db() as db:
            rows = db.execute(_DESKS).fetchall()
        return [Desk(row[0], row[1], row[2], tuple(row[3]), tuple(row[4]), tuple(row[5])) for row in rows]

    def create_desk(self, desk: Desk) -> Desk | None:
        with self._db() as db:
            row = db.execute(
                """
                INSERT INTO mfactory_desks (org_id, name, made_by)
                SELECT id, %s, %s FROM mfactory_orgs ORDER BY id LIMIT 1
                ON CONFLICT (org_id, name) DO NOTHING
                RETURNING id
                """,
                (desk.name, desk.made_by),
            ).fetchone()
            if row is None:
                return None
            made: Desk = replace(desk, id=row[0])
            _fill_desk(db, made)
        return made

    def update_desk(self, desk: Desk) -> bool:
        try:
            with self._db() as db:
                db.execute("UPDATE mfactory_desks SET name = %s WHERE id = %s", (desk.name, desk.id))
                for table in ("mfactory_desk_projects", "mfactory_desk_teams", "mfactory_desk_users"):
                    db.execute(f"DELETE FROM {table} WHERE desk_id = %s", (desk.id,))
                _fill_desk(db, desk)
        except psycopg.errors.UniqueViolation:
            return False
        return True

    def delete_desk(self, desk_id: int) -> None:
        with self._db() as db:
            db.execute("DELETE FROM mfactory_desks WHERE id = %s", (desk_id,))

    def desk_projects(self, user_id: int) -> set[str]:
        with self._db() as db:
            rows = db.execute(
                """
                SELECT p.project FROM mfactory_desk_projects p WHERE p.desk_id IN (
                    SELECT desk_id FROM mfactory_desk_users WHERE user_id = %s
                    UNION
                    SELECT dt.desk_id FROM mfactory_desk_teams dt
                    JOIN mfactory_team_members m ON m.team_id = dt.team_id WHERE m.user_id = %s
                )
                """,
                (user_id, user_id),
            ).fetchall()
        return {row[0] for row in rows}

    def accounts(self, user_id: int) -> dict[Provider, str]:
        with self._db() as db:
            rows = db.execute(
                "SELECT provider, account FROM mfactory_user_accounts WHERE user_id = %s", (user_id,)
            ).fetchall()
        return {provider: account for provider, account in rows}

    def account_user(self, provider: Provider, account: str) -> User | None:
        with self._db() as db:
            row = db.execute(
                f"""
                SELECT {_USER} FROM mfactory_user_accounts a JOIN mfactory_users u ON u.id = a.user_id
                WHERE a.provider = %s AND a.account = %s AND u.active
                """,
                (provider, account),
            ).fetchone()
        return None if row is None else User(*row)

    def set_account(self, user_id: int, provider: Provider, account: str) -> bool:
        with self._db() as db:
            if not account:
                db.execute(
                    "DELETE FROM mfactory_user_accounts WHERE user_id = %s AND provider = %s", (user_id, provider)
                )
                return True
            holder = db.execute(
                "SELECT user_id FROM mfactory_user_accounts WHERE provider = %s AND account = %s", (provider, account)
            ).fetchone()
            if holder is not None and holder[0] != user_id:
                return False
            db.execute(
                """
                INSERT INTO mfactory_user_accounts (user_id, provider, account) VALUES (%s, %s, %s)
                ON CONFLICT (user_id, provider) DO UPDATE SET account = excluded.account
                """,
                (user_id, provider, account),
            )
        return True


def _fill_desk(db: psycopg.Connection[Any], desk: Desk) -> None:
    """Add the desk's projects, teams and users. A team or user removed meanwhile is left out."""
    for project in desk.projects:
        db.execute("INSERT INTO mfactory_desk_projects (desk_id, project) VALUES (%s, %s)", (desk.id, project))
    db.execute(
        "INSERT INTO mfactory_desk_teams (desk_id, team_id) SELECT %s, id FROM mfactory_teams WHERE slug = ANY(%s)",
        (desk.id, list(desk.teams)),
    )
    db.execute(
        "INSERT INTO mfactory_desk_users (desk_id, user_id) SELECT %s, id FROM mfactory_users WHERE username = ANY(%s)",
        (desk.id, list(desk.users)),
    )
