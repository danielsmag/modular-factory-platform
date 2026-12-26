"""Masks secrets in text that is about to be kept, such as a job's trace.

A ``Redactor`` replaces each secret it was given by name of value (the worker's keys and tokens), and anything that
has the shape of a well-known credential (an Anthropic or OpenAI key, a GitHub token, an AWS access key, a Slack token,
a PEM private key, a ``Bearer`` token), with ``[secret]``. It reads text whole, so a secret is caught wherever it sits,
and a trace that rewrites a growing text on each write catches a secret that arrived in pieces.
"""

import re
from collections.abc import Iterable, Mapping
from typing import Any, Final

MASK: Final = "[secret]"
MIN_SECRET_CHARS: Final = 8
"""A shorter value is not masked by value: it would hide ordinary words, and it is not a key."""
SECRET_NAME_SUFFIXES: Final[tuple[str, ...]] = ("_KEY", "_TOKEN", "_SECRET", "_PASSWORD")

_SHAPES: Final[tuple[str, ...]] = (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
    r"sk-ant-[A-Za-z0-9_-]{8,}",
    r"sk-[A-Za-z0-9_-]{20,}",
    r"gh[pousr]_[A-Za-z0-9]{20,}",
    r"github_pat_[A-Za-z0-9_]{20,}",
    r"AKIA[0-9A-Z]{16}",
    r"xox[abprs]-[A-Za-z0-9-]{10,}",
    r"mfp_[A-Za-z0-9_-]{20,}",  # the platform's own API tokens
    r"(?i:bearer)\s+[A-Za-z0-9._~+/=-]{8,}",
)


def env_secrets(env: Mapping[str, str]) -> list[str]:
    """The values of the variables named like a secret: ``ANTHROPIC_API_KEY``, ``MFACTORY_GITHUB_TOKEN``."""
    return [value for name, value in env.items() if name.upper().endswith(SECRET_NAME_SUFFIXES) and value]


class Redactor:
    def __init__(self, secrets: Iterable[str] = ()) -> None:
        known: list[str] = sorted({s for s in secrets if len(s) >= MIN_SECRET_CHARS}, key=len, reverse=True)
        parts: list[str] = [re.escape(s) for s in known] + list(_SHAPES)  # the longest first, so none is cut short
        self._pattern: re.Pattern[str] = re.compile("|".join(f"(?:{p})" for p in parts), re.DOTALL)

    def __call__(self, text: str) -> str:
        return self._pattern.sub(MASK, text)

    def data(self, value: Any) -> Any:
        """``value`` with every string in it (also inside a dict or a list) masked."""
        if isinstance(value, str):
            return self(value)
        if isinstance(value, Mapping):
            return {key: self.data(item) for key, item in value.items()}
        if isinstance(value, list | tuple):
            return [self.data(item) for item in value]
        return value
