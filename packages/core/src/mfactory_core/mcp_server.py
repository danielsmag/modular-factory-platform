"""An MCP server the platform's agents may use, as a connection describes it: an address and how to sign in.

An ``mcp`` connection holds both. A ``github`` or ``jira`` connection has its system's own hosted server, so there is
nothing more to fill in. It is read by the connection's Test button, by ``mfactory-cli eval`` and by the worker.
"""

import base64
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final

from mfactory_core.endpoint import Endpoint, EndpointError, endpoint
from mfactory_core.errors import FactoryError

CONN_TYPE: Final = "mcp"
GITHUB_API_URL: Final = "https://api.github.com"
GITHUB_MCP_URL: Final = "https://api.githubcopilot.com/mcp/"
GITHUB_TOOLSETS: Final = "repos,issues,pull_requests"
"""What ``read`` gives of GitHub. Every tool's schema is sent to the model on each turn, so not all of them."""
ATLASSIAN_MCP_URL: Final = "https://mcp.atlassian.com/v2/mcp"
"""Jira, and Confluence when the token has its scopes."""


class McpServerError(FactoryError):
    """The connection does not describe a server that can be used."""


@dataclass(frozen=True, slots=True)
class McpServer:
    name: str
    """What ``agent.yaml`` calls it. Its tools are named ``<name>__<tool>``."""
    url: str
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)  # never in a log
    secrets: tuple[str, ...] = field(default=(), repr=False)
    """Every value a trace must not keep."""
    reads_only: bool = False
    """The credential cannot write, so ``agent.yaml`` cannot name a tool that does."""
    note: str = ""
    """Added to each tool's description: what the model needs to call it."""


def server_for(name: str, conn_type: str, values: Mapping[str, str], *, read: bool) -> McpServer:
    """The server of a connection. ``read``: the agent asked for the tools that only read. Raises McpServerError."""
    if conn_type == CONN_TYPE:
        return mcp_server(name, values)
    if conn_type == "github":
        api: str = values.get("api_url", "").rstrip("/") or GITHUB_API_URL
        if api != GITHUB_API_URL:
            raise McpServerError(f"{name}: GitHub's MCP server is for github.com. For {api} add an mcp connection")
        return github_server(name, values.get("token", ""), read=read)
    if conn_type == "jira":
        return jira_server(name, values)
    if conn_type == "github_app":
        raise McpServerError(f"{name}: a github_app connection works on the platform only. Here use a github one")
    raise McpServerError(f"{name}: a {conn_type} connection has no MCP server. Agents use mcp, github and jira ones")


def github_server(name: str, token: str, *, read: bool, reads_only: bool = False) -> McpServer:
    """GitHub's hosted server. ``token`` is a personal one or a GitHub App's."""
    if not token:
        raise McpServerError(f"{name}: the connection has no token")
    headers: dict[str, str] = {
        "Authorization": f"Bearer {token}",
        "X-MCP-Toolsets": GITHUB_TOOLSETS if read else "all",
    }
    if read:
        headers["X-MCP-Readonly"] = "true"
    return McpServer(name, GITHUB_MCP_URL, headers, (token,), reads_only=reads_only)


def jira_server(name: str, values: Mapping[str, str]) -> McpServer:
    """Atlassian's hosted server, signed in with the account's email and API token."""
    email, token = values.get("email", ""), values.get("token", "")
    if not email or not token:
        raise McpServerError(f"{name}: the connection needs the account's email and API token")
    basic: str = base64.b64encode(f"{email}:{token}".encode()).decode()
    site: str = values.get("url", "").rstrip("/")
    note: str = f"The connection's Atlassian site is {site}." if site else ""
    return McpServer(name, ATLASSIAN_MCP_URL, {"Authorization": f"Basic {basic}"}, (token, basic), note=note)


def mcp_server(name: str, values: Mapping[str, str]) -> McpServer:
    """The server of an ``mcp`` connection's ``values`` (``url``, ``token``, ``headers``). Raises McpServerError."""
    try:
        found: Endpoint = endpoint(name, values)
    except EndpointError as e:
        raise McpServerError(str(e)) from None
    return McpServer(name, found.url, found.headers, found.secrets)
