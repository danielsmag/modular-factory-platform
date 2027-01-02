"""``mfactory-egress``: the sandbox's only way out. An HTTPS proxy that lets commands reach the hosts it lists.

The sandbox's network has no route to the internet, so a command that ignores the proxy settings reaches nothing. The
proxy answers ``CONNECT host:443`` only. It resolves the name itself and connects to the address it checked, so a
listed name that points at a private address (this machine, the local network, a cloud's metadata service) is refused.

It does not open the encryption: it knows the host a command asked for, not what was sent there.
"""

import argparse
import asyncio
import contextlib
import ipaddress
import logging
import os
import re
import signal
import socket
import sys
from collections.abc import Awaitable, Callable, Iterable
from typing import Final

log = logging.getLogger("mfactory.egress")

EXTRA_HOSTS_ENV: Final = "MFACTORY_SANDBOX_EXTRA_HOSTS"
DEFAULT_HOSTS: Final[tuple[str, ...]] = (
    "pypi.org",
    "files.pythonhosted.org",
    "registry.npmjs.org",
    "registry.yarnpkg.com",
)
"""What Python and Node, the languages of the sandbox's image, install packages from."""
PORT: Final = 443
HANDSHAKE_SECONDS: Final = 10.0
IDLE_SECONDS: Final = 300.0
"""A tunnel that carried nothing either way for this long is closed."""
_CHUNK: Final = 64 * 1024
_HOST: Final = re.compile(r"[a-z0-9_]([a-z0-9_.-]{0,251}[a-z0-9_])?")
_PATTERN: Final = re.compile(rf"\*|(\*\.)?{_HOST.pattern}")

type Stream = tuple[asyncio.StreamReader, asyncio.StreamWriter]
type Dial = Callable[[str, int], Awaitable[Stream]]


class RefusedError(Exception):
    """The proxy will not make this connection. ``status`` is the HTTP answer, the message its reason."""

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status = status


class AllowedHosts:
    """Host names: ``example.com`` is that host, ``*.example.com`` every host below it, ``*`` every host."""

    def __init__(self, patterns: Iterable[str]) -> None:
        self._patterns: frozenset[str] = frozenset(p.strip().lower() for p in patterns if p.strip())
        for pattern in self._patterns:
            if _PATTERN.fullmatch(pattern) is None:
                raise ValueError(f'"{pattern}" is not a host: write example.com, *.example.com or *')

    def __contains__(self, host: str) -> bool:
        if "*" in self._patterns or host in self._patterns:
            return True
        labels: list[str] = host.split(".")
        return any("*." + ".".join(labels[i:]) in self._patterns for i in range(1, len(labels)))

    def __str__(self) -> str:
        return ", ".join(sorted(self._patterns))


async def dial_public(host: str, port: int) -> Stream:
    """Connect to ``host`` at a public address. Raises RefusedError when it has none, OSError when none answers."""
    found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses: list[str] = [str(info[4][0]) for info in found]
    public: list[str] = [a for a in dict.fromkeys(addresses) if _is_public(a)]
    if not public:
        raise RefusedError(403, f"{host} has no public address")
    failure: OSError | None = None
    for address in public:
        try:
            async with asyncio.timeout(HANDSHAKE_SECONDS):
                return await asyncio.open_connection(address, port)
        except OSError as e:  # TimeoutError is one
            failure = e
    assert failure is not None
    raise failure


class EgressProxy:
    """``dial`` makes the connection out, so a test needs no network."""

    def __init__(self, allowed: AllowedHosts, dial: Dial = dial_public) -> None:
        self._allowed = allowed
        self._dial = dial

    async def serve(self, host: str, port: int) -> asyncio.Server:
        return await asyncio.start_server(self._handle, host, port)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        remote: asyncio.StreamWriter | None = None
        try:
            try:
                host: str = await self._asked_host(reader)
                remote_reader, remote = await self._dial(host, PORT)
            except RefusedError as e:
                log.warning("refused: %s", e)
                await _answer(writer, e.status, str(e))
                return
            except OSError as e:
                log.warning("cannot connect: %s", e)
                await _answer(writer, 502, "cannot connect to the host")
                return
            log.info("connected to %s", host)
            await _answer(writer, 200, "connected")
            await _tunnel((reader, writer), (remote_reader, remote))
        except OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError:
            pass  # one side went away, went quiet, or never spoke HTTP
        finally:
            for side in (writer, remote):
                if side is not None:
                    side.close()

    async def _asked_host(self, reader: asyncio.StreamReader) -> str:
        """The host of a ``CONNECT`` the proxy allows. Raises RefusedError for any other request."""
        async with asyncio.timeout(HANDSHAKE_SECONDS):
            head: bytes = await reader.readuntil(b"\r\n\r\n")
        method, _, rest = head.decode("latin-1").partition(" ")
        if method != "CONNECT":
            raise RefusedError(405, "only https is allowed from the sandbox")
        name, _, port = rest.partition(" ")[0].rpartition(":")
        host: str = name.lower().rstrip(".")
        if _HOST.fullmatch(host) is None:
            raise RefusedError(400, "not a host name")
        if port != str(PORT):
            raise RefusedError(403, f"only port {PORT} is allowed from the sandbox")
        if host not in self._allowed:
            raise RefusedError(403, f"{host} is not allowed: add it to {EXTRA_HOSTS_ENV} in .env")
        return host


async def _answer(writer: asyncio.StreamWriter, status: int, reason: str) -> None:
    """The reason is in the status line, since that is what pip and npm show."""
    length: str = "" if status == 200 else "Content-Length: 0\r\nConnection: close\r\n"
    writer.write(f"HTTP/1.1 {status} {reason}\r\n{length}\r\n".encode("latin-1"))
    await writer.drain()


async def _tunnel(one: Stream, other: Stream) -> None:
    """Copy both ways until both sides are done, or nothing moved for IDLE_SECONDS."""
    now: Callable[[], float] = asyncio.get_running_loop().time

    async def copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while data := await reader.read(_CHUNK):
            idle.reschedule(now() + IDLE_SECONDS)
            writer.write(data)
            await writer.drain()
        writer.write_eof()

    async with asyncio.timeout(IDLE_SECONDS) as idle:
        copies = [asyncio.ensure_future(copy(one[0], other[1])), asyncio.ensure_future(copy(other[0], one[1]))]
        try:
            await asyncio.gather(*copies)
        finally:
            for task in copies:
                task.cancel()
            await asyncio.gather(*copies, return_exceptions=True)


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.partition("%")[0])
    return ip.is_global and not ip.is_multicast


async def _serve_until_stopped(proxy: EgressProxy, host: str, port: int) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, stop.set)
    server: asyncio.Server = await proxy.serve(host, port)
    await stop.wait()
    server.close()


def main() -> int:
    parser = argparse.ArgumentParser(prog="mfactory-egress", description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")  # noqa: S104 - inside its own container network
    parser.add_argument("--port", type=int, default=8791)
    options = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        allowed = AllowedHosts([*DEFAULT_HOSTS, *os.environ.get(EXTRA_HOSTS_ENV, "").split(",")])
    except ValueError as e:
        print(f"Error: {EXTRA_HOSTS_ENV}: {e}", file=sys.stderr)
        return 1
    log.info("the sandbox may reach: %s", allowed)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_serve_until_stopped(EgressProxy(allowed), options.host, options.port))
    return 0


if __name__ == "__main__":
    sys.exit(main())
