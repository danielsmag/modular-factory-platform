"""One copy of the scheduler at a time: a PostgreSQL advisory lock, as Airflow's scheduler is run.

The lock belongs to a database session, which this keeps open for as long as the scheduler runs. A copy that
dies, or loses its connection, gives the lock up and another copy takes it on its next try.
"""

import logging
from logging import Logger
from typing import Any, Final

import psycopg

LOCK_KEY: Final = 0x6D667363686564
"""``mfsched``: the number every copy of the scheduler asks for."""

log: Logger = logging.getLogger("mfactory.scheduler")


class AdvisoryLock:
    def __init__(self, url: str, key: int = LOCK_KEY) -> None:
        self._url: str = url
        self._key: int = key
        self._db: psycopg.Connection[Any] | None = None

    def held(self) -> bool:
        """True while this copy holds the lock. Tries to take it when it does not, and says so in the log."""
        try:
            if self._db is not None and not self._db.closed:
                self._db.execute("SELECT 1")  # the session is still there, so the lock is
                return True
            self._db = None
            db: psycopg.Connection[Any] = psycopg.connect(self._url, autocommit=True, connect_timeout=5)
        except psycopg.Error as e:
            self._db = None
            log.warning("cannot reach the database: %s", str(e).strip().splitlines()[0])
            return False
        row: Any | None = db.execute("SELECT pg_try_advisory_lock(%s)", (self._key,)).fetchone()
        if row is None or not row[0]:
            db.close()
            log.info("another scheduler holds the lock: waiting")
            return False
        self._db = db
        log.info("holding the lock: this is the scheduler")
        return True

    def release(self) -> None:
        """Let go, so another copy can take over at once."""
        if self._db is not None:
            self._db.close()
            self._db = None
