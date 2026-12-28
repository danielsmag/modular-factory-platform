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
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from contextlib import ExitStack, asynccontextmanager, contextmanager
from functools import partial
from typing import Any, Final

import httpx2
from anyio.from_thread import BlockingPortal, start_blocking_portal
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult, TextContent, Tool

from mfactory.sdk import Connection
from mfactory_agents.model import AgentError, ConnectionTools
from mfactory_agents.runner import SchemaTool
from mfactory_agents.workspace_tools import cut
from mfactory_core.mcp_server import CONN_TYPE, McpServer, mcp_server

log = logging.getLogger("mfactory.agents")

CONNECT_SECONDS: Final = 30.0
CALL_SECONDS: Final = 60.0
"""The longest one tool call may take."""
MAX_NAME_CHARS: Final = 64
"""The longest tool name every model provider takes."""

type FindConnection = Callable[[str], Connection]
"""The connection with an id, as ``Connection.get``. Raises when there is none."""


class ToolsUnavailableError(AgentError):
    """A connection the agent names is missing, is not for agents, or its server refuses or does not answer."""


def server_of(conn_id: str, find: FindConnection) -> McpServer:
    """The MCP server of connection ``conn_id``. Raises ToolsUnavailableError."""
    try:
        connection: Connection = find(conn_id)
        if connection.conn_type == CONN_TYPE:
            return mcp_server(conn_id, connection.values)
    except Exception as e:  # each store has its own errors, and none of them may end the worker
        raise ToolsUnavailableError(f'cannot use the connection "{conn_id}": {e}') from e
    raise ToolsUnavailableError(
        f'cannot use the connection "{conn_id}": it is of type {connection.conn_type}, and agents use {CONN_TYPE} ones'
    )


@contextmanager
def connection_tools(wanted: Mapping[str, ConnectionTools], find: FindConnection) -> Iterator[list[SchemaTool]]:
    """The tools of the ``wanted`` connections, usable until the block ends. Raises ToolsUnavailableError."""
    servers: list[tuple[McpServer, ConnectionTools]] = [(server_of(name, find), use) for name, use in wanted.items()]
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
        return [tool for tool in offered if tool.annotations is not None and tool.annotations.read_only_hint is True]
    absent: list[str] = sorted(set(use) - {tool.name for tool in offered})
    if absent:
        raise ToolsUnavailableError(
            f'the connection "{server.name}" has no tool {", ".join(absent)}. '
            f"It offers: {', '.join(tool.name for tool in offered) or 'none'}"
        )
    return [tool for tool in offered if tool.name in use]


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

    return SchemaTool(tool_name(server.name, tool.name), tool.description or tool.name, tool.input_schema, call)


def _text(result: CallToolResult) -> str:
    parts: list[str] = [
        part.text if isinstance(part, TextContent) else f"({part.type}, not shown)" for part in result.content
    ]
    if not parts and result.structured_content is not None:
        return json.dumps(result.structured_content, ensure_ascii=False)
    return "\n".join(parts) or "(no answer)"


def _reason(error: BaseException) -> str:
    """What went wrong, from inside the groups an event loop wraps errors in."""
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]
    return str(error) or type(error).__name__
