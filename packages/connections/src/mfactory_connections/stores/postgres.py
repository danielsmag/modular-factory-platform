"""Connections in the platform's PostgreSQL database, each one's values encrypted with Fernet.

The address is ``MFACTORY_DATABASE_URL`` (``postgresql://user:password@host:5432/db``) and the key is
``MFACTORY_FERNET_KEY``; ``mfactory connections generate-key`` prints a new one. Several keys,
separated by commas, allow rotation as in Airflow: the first encrypts, any of them decrypts. The type
and description are kept in clear so the list can be shown without decrypting.
"""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, ClassVar, Final, Self

import psycopg
from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from mfactory_connections.base import Connection, ConnectionsError
from mfactory_connections.stores.base import ConnectionStore, StoreContext

URL_ENV: Final = "MFACTORY_DATABASE_URL"
KEY_ENV: Final = "MFACTORY_FERNET_KEY"
TABLE: Final = "mfactory_connections"
_SCHEMA: Final = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
    conn_id     text PRIMARY KEY,
    conn_type   text NOT NULL,
    description text NOT NULL DEFAULT '',
    secret      bytea NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
)
"""


def generate_key() -> str:
    return Fernet.generate_key().decode()


def fernet(keys: str) -> MultiFernet:
    try:
        return MultiFernet([Fernet(key.strip().encode()) for key in keys.split(",") if key.strip()])
    except ValueError as e:
        raise ConnectionsError(
            f"{KEY_ENV} is not a Fernet key ({e}). Make one with `mfactory connections generate-key`"
        ) from None


class PostgresStore(ConnectionStore):
    kind: ClassVar[str] = "postgres"
    label: ClassVar[str] = "PostgreSQL (encrypted)"

    def __init__(self, connect: Callable[[], psycopg.Connection[Any]], crypto: MultiFernet) -> None:
        self._connect = connect
        self._crypto = crypto
        self._ready = False

    @classmethod
    def from_context(cls, context: StoreContext) -> Self:
        url: str | None = context.env.get(URL_ENV)
        keys: str | None = context.env.get(KEY_ENV)
        if not url:
            raise ConnectionsError(f"the postgres store needs {URL_ENV}, as postgresql://user:password@host:5432/db")
        if not keys:
            raise ConnectionsError(
                f"the postgres store needs {KEY_ENV}. Make one with `mfactory connections generate-key`"
            )
        return cls(lambda: psycopg.connect(url, connect_timeout=5), fernet(keys))

    @contextmanager
    def _db(self) -> Iterator[psycopg.Connection[Any]]:
        try:
            with self._connect() as db:
                if not self._ready:
                    db.execute(_SCHEMA)
                    self._ready = True
                yield db
        except psycopg.OperationalError as e:
            raise ConnectionsError(f"cannot reach the database ({URL_ENV}): {str(e).strip().splitlines()[0]}") from None

    def get(self, conn_id: str) -> Connection | None:
        with self._db() as db:
            row = db.execute(
                f"SELECT conn_type, description, secret FROM {TABLE} WHERE conn_id = %s", (conn_id,)
            ).fetchone()
        return None if row is None else self._open(conn_id, *row)

    def list(self) -> list[Connection]:
        with self._db() as db:
            rows = db.execute(
                f"SELECT conn_id, conn_type, description, secret FROM {TABLE} ORDER BY conn_id"
            ).fetchall()
        return [self._open(*row) for row in rows]

    def save(self, connection: Connection) -> None:
        record: dict[str, Any] = connection.to_record()
        secret: bytes = self._crypto.encrypt(json.dumps(record["values"]).encode())
        with self._db() as db:
            db.execute(
                f"""INSERT INTO {TABLE} (conn_id, conn_type, description, secret) VALUES (%s, %s, %s, %s)
                ON CONFLICT (conn_id) DO UPDATE SET conn_type = EXCLUDED.conn_type,
                description = EXCLUDED.description, secret = EXCLUDED.secret, updated_at = now()""",
                (connection.conn_id, record["conn_type"], record["description"], secret),
            )

    def delete(self, conn_id: str) -> bool:
        with self._db() as db:
            return db.execute(f"DELETE FROM {TABLE} WHERE conn_id = %s", (conn_id,)).rowcount > 0

    def _open(self, conn_id: str, conn_type: str, description: str, secret: bytes) -> Connection:
        try:
            values: Any = json.loads(self._crypto.decrypt(bytes(secret)))
        except InvalidToken:
            raise ConnectionsError(
                f"{conn_id}: cannot decrypt it: {KEY_ENV} is not the key it was saved with"
            ) from None
        return Connection.from_record(conn_id, {"conn_type": conn_type, "description": description, "values": values})
