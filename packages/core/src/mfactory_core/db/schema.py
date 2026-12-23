"""Alembic schema for the platform database.

``mfactory-init`` (the compose file's init service) applies it. The postgres store does the same on first use.
Revision scripts live in ``migrations/`` and ship inside the core wheel.
"""

from pathlib import Path
from threading import Lock
from typing import Final

from alembic import command
from alembic.config import Config
from alembic.util.exc import CommandError
from sqlalchemy.exc import SQLAlchemyError

from mfactory_core.errors import DatabaseError

_URL_ENV: Final = "MFACTORY_DATABASE_URL"
# Alembic keeps the running migration in module globals, so one process upgrades one at a time.
_UPGRADE_LOCK: Final = Lock()


def script_location() -> str:
    """Directory Alembic reads for ``env.py`` and ``versions/``."""
    return str(Path(__file__).resolve().parent / "migrations")


def sqlalchemy_url(url: str) -> str:
    """``postgresql://`` as the psycopg 3 SQLAlchemy URL Alembic connects with."""
    if url.startswith("postgresql+") or url.startswith("postgres+"):
        return url
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url.removeprefix("postgres://")
    scheme: str = url.split("://", 1)[0]
    raise DatabaseError(f"{_URL_ENV} must be a postgresql:// URL (got {scheme}://)")


class DatabaseSchema:
    """Apply the packaged Alembic revisions to one database."""

    def __init__(self, url: str) -> None:
        self._url: str = url

    def upgrade(self) -> None:
        """Move the database to the newest revision. Safe to call more than once."""
        config: Config = Config()
        config.set_main_option("script_location", script_location())
        # ConfigParser treats % as interpolation. Passwords may contain it.
        config.set_main_option("sqlalchemy.url", sqlalchemy_url(self._url).replace("%", "%%"))
        try:
            with _UPGRADE_LOCK:
                command.upgrade(config, "head")
        except (CommandError, SQLAlchemyError) as e:
            raise DatabaseError(f"cannot apply the database schema: {e}") from e
