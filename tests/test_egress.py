"""The sandbox's proxy, over local ports: an allowed host is reached, and everything else is refused with the reason."""

import asyncio

from mfactory_sandbox.egress import AllowedHosts, EgressProxy, Stream, dial_public


async def _ask(port: int, request: str, sent: bytes = b"") -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"{request} HTTP/1.1\r\n\r\n".encode() + sent)
    writer.write_eof()
    answer: bytes = await reader.read()
    writer.close()
    return answer


def test_the_sandbox_reaches_only_the_allowed_hosts() -> None:
    async def scenario() -> None:
        async def shout(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            writer.write((await reader.read()).upper())
            writer.close()

        site = await asyncio.start_server(shout, "127.0.0.1", 0)
        site_port: int = site.sockets[0].getsockname()[1]

        async def dial(host: str, port: int) -> Stream:
            if host == "localhost":
                return await dial_public(host, port)  # the real one: an allowed name at a private address
            return await asyncio.open_connection("127.0.0.1", site_port)

        proxy = await EgressProxy(AllowedHosts(["pypi.org", "*.example.com", "localhost"]), dial).serve("127.0.0.1", 0)
        port: int = proxy.sockets[0].getsockname()[1]
        for host in ("pypi.org", "PyPI.org.", "a.b.example.com"):
            answer: bytes = await _ask(port, f"CONNECT {host}:443", b"hello")
            assert answer.startswith(b"HTTP/1.1 200 ") and answer.endswith(b"\r\n\r\nHELLO")
        for request, reason in (
            ("CONNECT evil.org:443", b"403 evil.org is not allowed: add it to MFACTORY_SANDBOX_EXTRA_HOSTS"),
            ("CONNECT example.com:443", b"403 example.com is not allowed"),
            ("CONNECT notpypi.org:443", b"403 notpypi.org is not allowed"),
            ("CONNECT pypi.org:22", b"403 only port 443"),
            ("CONNECT localhost:443", b"403 localhost has no public address"),
            ("GET http://pypi.org/", b"405 only https"),
        ):
            assert reason in await _ask(port, request)
        proxy.close()
        site.close()

    asyncio.run(scenario())
