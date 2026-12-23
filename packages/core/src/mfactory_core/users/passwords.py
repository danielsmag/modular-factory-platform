"""Password hashes, with scrypt from the standard library: ``scrypt$<log2 n>$<r>$<p>$<salt>$<hash>``."""

import base64
import hashlib
import hmac
import secrets
from typing import Final

_LOG_N: Final = 14
_R: Final = 8
_P: Final = 1
_SALT_BYTES: Final = 16


def _scrypt(password: str, salt: bytes, log_n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**log_n, r=r, p=p, dklen=32)


def hash_password(password: str) -> str:
    """The text to keep for ``password``. Each call salts it anew."""
    salt: bytes = secrets.token_bytes(_SALT_BYTES)
    made: bytes = _scrypt(password, salt, _LOG_N, _R, _P)
    parts: tuple[bytes, ...] = (salt, made)
    encoded: str = "$".join(base64.b64encode(part).decode() for part in parts)
    return f"scrypt${_LOG_N}${_R}${_P}${encoded}"


def verify_password(password: str, stored: str) -> bool:
    """Whether ``password`` is the one ``stored`` was made from. A text that is no hash matches nothing."""
    try:
        kind, log_n, r, p, salt, wanted = stored.split("$")
        if kind != "scrypt":
            return False
        made: bytes = _scrypt(password, base64.b64decode(salt), int(log_n), int(r), int(p))
        return hmac.compare_digest(made, base64.b64decode(wanted))
    except ValueError:
        return False
