"""Another system's address and how to sign in to it, as an ``mcp`` or an ``a2a`` connection holds them.

Both types have the same three fields: ``url``, ``token`` (sent as a bearer token) and ``headers`` (a JSON object).
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import SplitResult, urlsplit

from mfactory_core.errors import FactoryError


class EndpointError(FactoryError):
    """The connection does not describe an address that can be used."""


@dataclass(frozen=True, slots=True)
class Endpoint:
    url: str
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)  # never in a log
    secrets: tuple[str, ...] = field(default=(), repr=False)
    """Every value a trace must not keep."""


def endpoint(name: str, values: Mapping[str, str]) -> Endpoint:
    """The endpoint of the connection ``name``, from its ``values``. Raises EndpointError."""
    url: str = values.get("url", "").strip()
    _check_url(name, url)
    headers: dict[str, str] = {}
    if values.get("token"):
        headers["Authorization"] = f"Bearer {values['token']}"
    if values.get("headers"):
        try:
            extra: object = json.loads(values["headers"])
        except json.JSONDecodeError as e:
            raise EndpointError(f"{name}: headers is not JSON: {e}") from None
        if not isinstance(extra, dict):
            raise EndpointError(f"{name}: headers must be a JSON object")
        headers |= {str(key): str(value) for key, value in extra.items()}
    # Each header whole, and without the ``Bearer`` or ``Basic`` before it.
    secrets = tuple(part for value in headers.values() for part in (value, value.rpartition(" ")[2]))
    return Endpoint(url, headers, secrets)


def _check_url(name: str, url: str) -> None:
    """HTTPS, as the token goes with every request. Plain HTTP only on this machine or the compose network."""
    try:
        parts: SplitResult = urlsplit(url)
        host: str = parts.hostname or ""
    except ValueError:
        raise EndpointError(f"{name}: the URL cannot be read") from None
    near: bool = host == "127.0.0.1" or (host != "" and "." not in host and ":" not in host)
    if not host or not (parts.scheme == "https" or (parts.scheme == "http" and near)):
        raise EndpointError(f"{name}: the URL must start with https:// (http:// only for a service beside this one)")
