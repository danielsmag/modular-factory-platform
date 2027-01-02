"""Signing in: a password gives a session token, and the token says who is asking."""

import hashlib
import secrets
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Final

from mfactory_core.errors import FactoryError
from mfactory_core.users.model import User
from mfactory_core.users.passwords import hash_password, verify_password
from mfactory_core.users.store import UserStore

MAX_FAILURES: Final = 5
FAILURE_WINDOW: Final = timedelta(minutes=15)
# An unknown username is checked against this, so it takes as long as a wrong password.
_NOBODY: Final = hash_password(secrets.token_hex(16))


class SignInError(FactoryError):
    """The username and the password do not go together."""


class TooManyTriesError(SignInError):
    """The username had too many wrong passwords lately."""


def _now() -> datetime:
    return datetime.now(UTC)


def token_digest(token: str) -> str:
    """What a session is kept under."""
    return hashlib.sha256(token.encode()).hexdigest()


class Auth:
    """Wrong passwords are counted in memory, by username: a restart forgets them."""

    def __init__(self, store: UserStore, session_days: int, clock: Callable[[], datetime] = _now) -> None:
        self._store = store
        self._lifetime = timedelta(days=session_days)
        self._clock = clock
        self._failures: dict[str, list[datetime]] = {}
        self._guard = threading.Lock()

    @property
    def session_seconds(self) -> int:
        return int(self._lifetime.total_seconds())

    def sign_in(self, username: str, password: str) -> tuple[str, User]:
        """A new session's token, and whose it is. Raises SignInError or UserStoreError."""
        name: str = username.strip().lower()
        now: datetime = self._clock()
        with self._guard:
            recent: list[datetime] = [at for at in self._failures.get(name, []) if now - at < FAILURE_WINDOW]
            if len(recent) >= MAX_FAILURES:
                raise TooManyTriesError("too many wrong passwords for this username: try again in 15 minutes")
            # Counted before the check, so tries made at the same time cannot all slip under the limit.
            self._failures[name] = [*recent, now]
        found: tuple[User, str] | None = self._store.credentials(name)
        right: bool = verify_password(password, found[1] if found else _NOBODY)
        if found is None or not right or not found[0].active:
            raise SignInError("wrong username or password")
        with self._guard:
            self._failures.pop(name, None)
        token: str = secrets.token_urlsafe(32)
        self._store.add_session(token_digest(token), found[0].id, now + self._lifetime)
        return token, found[0]

    def user_of(self, token: str) -> User | None:
        return self._store.session_user(token_digest(token), self._clock())

    def user_of_token(self, token: str) -> User | None:
        """Whose API token it is (``Authorization: Bearer``). None once it has run out."""
        return self._store.token_user(token_digest(token), self._clock())

    def sign_out(self, token: str) -> None:
        self._store.drop_session(token_digest(token))
