"""The tools of the systems an agent's ``connections`` name, from their MCP servers, for one run.

``agent.yaml`` says which connections an agent may use and what of each: ``read``, every tool the server marks as
read-only, or the tools it names. A tool that is not marked counts as one that writes, so it has to be named.

A server that cannot be used stops the run before it starts (``ToolsUnavailableError``). A tool that fails during the
run answers with the reason, as the workspace tools do, so the model can go on without it.

The ``run`` extra's: importing it needs ``mcp``.
"""

import hashlib
import json
import logging
import re
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, asynccontextmanager, contextmanager
from functools import partial
from typing import Any, Final

import httpx2
from anyio.from_thread import BlockingPortal, start_blocking_portal
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult, ContentBlock, EmbeddedResource, TextContent, TextResourceContents, Tool

from mfactory.sdk import Connection
from mfactory_agents.model import AgentError, ConnectionTools
from mfactory_agents.runner import SchemaTool
from mfactory_agents.workspace_tools import cut
from mfactory_core.mcp_server import McpServer, server_for

log = logging.getLogger("mfactory.agents")

CONNECT_SECONDS: Final = 30.0
MAX_NAMED_TOOLS: Final = 30
"""The most tool names an error lists."""
CALL_SECONDS: Final = 60.0
"""The longest one tool call may take."""
MAX_NAME_CHARS: Final = 64
"""The longest tool name every model provider takes."""

type FindConnection = Callable[[str], Connection]
"""The connection with an id, as ``Connection.get``. Raises when there is none."""
type ServerOf = Callable[[str, ConnectionTools], McpServer]
"""The server of a connection ``agent.yaml`` names, for what the agent uses of it. Raises ToolsUnavailableError."""


class ToolsUnavailableError(AgentError):
    """A connection the agent names is missing, is not for agents, or its server refuses or does not answer."""


def servers_from(find: FindConnection) -> ServerOf:
    """Each connection as it is stored: what ``mfactory-cli eval`` uses. The worker resolves its own."""

    def server_of(conn_id: str, use: ConnectionTools) -> McpServer:
        try:
            connection: Connection = find(conn_id)
            return server_for(conn_id, connection.conn_type, connection.values, read=use == "read")
        except Exception as e:  # each store has its own errors, and none of them may end the worker
            raise ToolsUnavailableError(f'cannot use the connection "{conn_id}": {e}') from e

    return server_of


def resolve(wanted: Mapping[str, ConnectionTools], server_of: ServerOf) -> list[tuple[McpServer, ConnectionTools]]:
    """The server of each ``wanted`` connection, with what is used of it. Raises ToolsUnavailableError."""
    return [(server_of(name, use), use) for name, use in wanted.items()]


@contextmanager
def connection_tools(servers: Sequence[tuple[McpServer, ConnectionTools]]) -> Iterator[list[SchemaTool]]:
    """The tools of the ``servers``, usable until the block ends. Raises ToolsUnavailableError."""
    if not servers:
        yield []
        return
    # The runner is not async and the client is, so the client lives on an event loop of its own thread.
    with start_blocking_portal() as portal:
        opened = ExitStack()
        try:
            tools: list[SchemaTool] = []
            for server, use in servers:
                try:
                    client: Client = opened.enter_context(portal.wrap_async_context_manager(_connect(server)))
                    offered: list[Tool] = portal.call(_offered, client)
                except Exception as e:  # the network, the server's answer or its refusal
                    raise ToolsUnavailableError(f'cannot use the connection "{server.name}": {_reason(e)}') from e
                tools += [_tool(portal, client, server, tool) for tool in _allowed(server, offered, use)]
            yield tools
        finally:
            try:
                opened.close()
            except Exception as e:  # the run is over: a server that is gone does not take its result
                log.warning("cannot close a connection's MCP server: %s", _reason(e))


@asynccontextmanager
async def _connect(server: McpServer) -> AsyncIterator[Client]:
    timeout = httpx2.Timeout(CONNECT_SECONDS, read=CALL_SECONDS)
    async with (
        httpx2.AsyncClient(headers=dict(server.headers), timeout=timeout) as http,
        Client(streamable_http_client(server.url, http_client=http), read_timeout_seconds=CALL_SECONDS) as client,
    ):
        yield client


async def _offered(client: Client) -> list[Tool]:
    found: list[Tool] = []
    cursor: str | None = None
    while True:
        page = await client.list_tools(cursor=cursor)
        found += page.tools
        cursor = page.next_cursor
        if not cursor:
            return found


def _allowed(server: McpServer, offered: list[Tool], use: ConnectionTools) -> list[Tool]:
    if use == "read":
        reading: list[Tool] = [tool for tool in offered if _reads(tool)]
        if offered and not reading:  # an agent that silently has no tools would look as if it found nothing
            raise ToolsUnavailableError(
                f'the connection "{server.name}" marks no tool as read-only: name the tools to use in agent.yaml'
            )
        return reading
    absent: list[str] = sorted(set(use) - {tool.name for tool in offered})
    if absent:
        names: list[str] = [tool.name for tool in offered]
        more: str = f" and {len(names) - MAX_NAMED_TOOLS} more" if len(names) > MAX_NAMED_TOOLS else ""
        raise ToolsUnavailableError(
            f'the connection "{server.name}" has no tool {", ".join(absent)}. '
            f"It offers: {', '.join(names[:MAX_NAMED_TOOLS]) or 'none'}{more}"
        )
    named: list[Tool] = [tool for tool in offered if tool.name in use]
    writing: list[str] = [tool.name for tool in named if not _reads(tool)]
    if server.reads_only and writing:
        raise ToolsUnavailableError(
            f'the connection "{server.name}" can only read for an agent, and {", ".join(writing)} writes'
        )
    return named


def _reads(tool: Tool) -> bool:
    return tool.annotations is not None and tool.annotations.read_only_hint is True


def tool_name(conn_id: str, name: str) -> str:
    """``jira__getIssue``: two systems can have a tool of one name. Kept to what every model provider takes."""
    full: str = re.sub(r"[^A-Za-z0-9_-]", "_", f"{conn_id}__{name}")
    if len(full) <= MAX_NAME_CHARS:
        return full
    return f"{full[: MAX_NAME_CHARS - 9]}_{hashlib.sha256(full.encode()).hexdigest()[:8]}"


def _tool(portal: BlockingPortal, client: Client, server: McpServer, tool: Tool) -> SchemaTool:
    def call(args: Mapping[str, Any]) -> str:
        try:
            result: CallToolResult = portal.call(partial(client.call_tool, tool.name, dict(args)))
        except Exception as e:
            return f"error: {_reason(e)}"
        return cut(f"error: {_text(result)}" if result.is_error else _text(result))

    description: str = " ".join(part for part in (tool.description or tool.name, server.note) if part)
    return SchemaTool(tool_name(server.name, tool.name), description, tool.input_schema, call, read_only=_reads(tool))


def _text(result: CallToolResult) -> str:
    parts: list[str] = [_part(part) for part in result.content]
    if not parts and result.structured_content is not None:
        return json.dumps(result.structured_content, ensure_ascii=False)
    return "\n".join(parts) or "(no answer)"


def _part(part: ContentBlock) -> str:
    """One piece of an answer. A file comes as an embedded resource, as GitHub's ``get_file_contents`` gives it."""
    if isinstance(part, TextContent):
        return part.text
    if isinstance(part, EmbeddedResource) and isinstance(part.resource, TextResourceContents):
        return part.resource.text
    return f"({part.type}, not shown)"


def _reason(error: BaseException) -> str:
    """What went wrong, from inside the groups an event loop wraps errors in."""
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]
    return str(error) or type(error).__name__
