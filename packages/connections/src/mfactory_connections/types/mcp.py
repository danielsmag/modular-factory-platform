"""Any system with an MCP server: agents that name the connection may use its tools."""

import asyncio
from typing import ClassVar

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from mfactory_connections.base import TIMEOUT_SECONDS, Connection, Field, HttpGet, TestResult
from mfactory_core.mcp_server import McpServer, McpServerError, mcp_server


class McpConnection(Connection):
    conn_type: ClassVar[str] = "mcp"
    label: ClassVar[str] = "MCP server (tools for agents)"
    fields: ClassVar[tuple[Field, ...]] = (
        Field("url", "Server URL", required=True, help="https://mcp.example.com/mcp"),
        Field(
            "token",
            "Token",
            secret=True,
            help="Sent as a bearer token. Agents can reach all that it can, and an issue's text may steer them: "
            "give it as little as you can.",
        ),
        Field("headers", "Extra headers (JSON)", secret=True, help='{"X-Api-Key": "..."}'),
    )

    def test(self, http: HttpGet) -> TestResult:
        """Signs in and lists the tools: more than one plain request, so ``http`` is not what sends it."""
        try:
            server: McpServer = mcp_server(self.conn_id, self._values)
            names: list[str] = asyncio.run(asyncio.wait_for(_tools(server), TIMEOUT_SECONDS))
        except McpServerError as e:
            return TestResult(False, str(e))
        except Exception as e:  # the network, the server's answer or its refusal, wrapped by the event loop
            reason: BaseException = e
            while isinstance(reason, BaseExceptionGroup):
                reason = reason.exceptions[0]
            return TestResult(False, f"could not use {server.url}: {reason or type(reason).__name__}")
        return TestResult(True, f"{len(names)} tools: {', '.join(names) or 'none'}")


async def _tools(server: McpServer) -> list[str]:
    """The server's tools, the ones it marks as read-only named so."""
    async with (
        httpx2.AsyncClient(headers=dict(server.headers), timeout=TIMEOUT_SECONDS) as http,
        Client(streamable_http_client(server.url, http_client=http)) as client,
    ):
        names: list[str] = []
        cursor: str | None = None
        while True:
            page = await client.list_tools(cursor=cursor)
            for tool in page.tools:
                read: bool = tool.annotations is not None and tool.annotations.read_only_hint is True
                names.append(f"{tool.name} (read-only)" if read else tool.name)
            cursor = page.next_cursor
            if not cursor:
                return names
