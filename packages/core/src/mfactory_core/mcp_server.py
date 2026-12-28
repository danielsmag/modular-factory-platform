"""An MCP server the platform's agents may use, as an ``mcp`` connection describes it: an address and how to sign in.

It is read in two places that share no other package: the connection's Test button, and the run of an agent.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final
from urllib.parse import SplitResult, urlsplit

from mfactory_core.errors import FactoryError

CONN_TYPE: Final = "mcp"


class McpServerError(FactoryError):
    """The connection does not describe a server that can be used."""


@dataclass(frozen=True, slots=True)
class McpServer:
    name: str
    """The connection's id."""
    url: str
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)  # never in a log

    @property
    def secrets(self) -> list[str]:
        """Every value a trace must not keep: each header whole, and without the ``Bearer`` or ``Basic`` before it."""
        return [part for value in self.headers.values() for part in (value, value.rpartition(" ")[2])]


def mcp_server(name: str, values: Mapping[str, str]) -> McpServer:
    """The server of an ``mcp`` connection's ``values`` (``url``, ``token``, ``headers``). Raises McpServerError."""
    url: str = values.get("url", "").strip()
    _check_url(name, url)
    headers: dict[str, str] = {}
    if values.get("token"):
        headers["Authorization"] = f"Bearer {values['token']}"
    if values.get("headers"):
        try:
            extra: object = json.loads(values["headers"])
        except json.JSONDecodeError as e:
            raise McpServerError(f"{name}: headers is not JSON: {e}") from None
        if not isinstance(extra, dict):
            raise McpServerError(f"{name}: headers must be a JSON object")
        headers |= {str(key): str(value) for key, value in extra.items()}
    return McpServer(name, url, headers)


def _check_url(name: str, url: str) -> None:
    """HTTPS, as the token goes with every request. Plain HTTP only on this machine or the compose network."""
    try:
        parts: SplitResult = urlsplit(url)
        host: str = parts.hostname or ""
    except ValueError:
        raise McpServerError(f"{name}: the URL cannot be read") from None
    near: bool = host == "127.0.0.1" or (host != "" and "." not in host and ":" not in host)
    if not host or not (parts.scheme == "https" or (parts.scheme == "http" and near)):
        raise McpServerError(f"{name}: the URL must start with https:// (http:// only for a service beside this one)")
