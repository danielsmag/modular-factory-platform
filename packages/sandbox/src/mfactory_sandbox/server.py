"""The sandbox's HTTP API. Every request but ``/health`` carries ``Authorization: Bearer <token>``.

::

    PUT    /workspaces/{id}?hours=24         body: a .tar.gz of the repository; makes the workspace, or replaces it
    GET    /workspaces/{id}/tree[?base=1]    the files: path, git mode, git blob id. ``base``: as uploaded
    GET    /workspaces/{id}/files?path=      a file's bytes
    PUT    /workspaces/{id}/files?path=      body: the file's bytes
    DELETE /workspaces/{id}/files?path=      deletes a file (not a folder)
    POST   /workspaces/{id}/run              {"argv": [...]} or {"shell": "..."}, "timeout", "output_kb"
    DELETE /workspaces/{id}
"""

import hmac
import json
import logging
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, BinaryIO, Final
from urllib.parse import parse_qs, urlsplit

from mfactory_sandbox.errors import BadRequestError, NotFoundError, SandboxError, TooLargeError
from mfactory_sandbox.workspaces import MAX_FILE_BYTES, Workspaces

log = logging.getLogger("mfactory.sandbox")

MAX_ARCHIVE_UPLOAD: Final = 1024**3
MAX_JSON_BYTES: Final = 1024 * 1024
MAX_HOURS: Final = 24 * 30
MAX_TIMEOUT_SECONDS: Final = 3600
MAX_OUTPUT_KB: Final = 1024
_ROUTE: Final = re.compile(r"/workspaces/(?P<id>[^/]+)(?:/(?P<part>tree|files|run))?")


class _Body:
    """The request's body, no more than its Content-Length: what ``tarfile`` reads the upload from."""

    def __init__(self, stream: BinaryIO, length: int) -> None:
        self._stream = stream
        self._left = length

    def read(self, size: int = -1) -> bytes:
        wanted: int = self._left if size < 0 else min(size, self._left)
        data: bytes = self._stream.read(wanted)
        self._left -= len(data)
        return data


class SandboxServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], workspaces: Workspaces, token: str) -> None:
        super().__init__(address, _Handler)
        self.workspaces = workspaces
        self.token = token


def make_server(workspaces: Workspaces, token: str, host: str, port: int) -> SandboxServer:
    """The server, bound but not serving: ``serve_forever()`` starts it. Port 0 takes any free one."""
    return SandboxServer((host, port), workspaces, token)


class _Handler(BaseHTTPRequestHandler):
    server: SandboxServer
    timeout = 120
    """Seconds a client may be silent before its connection is dropped. A command running does not count: nothing is
    read from the client while it does."""

    def do_GET(self) -> None:  # noqa: N802 - the http.server names
        self._handle("GET")

    def do_PUT(self) -> None:  # noqa: N802
        self._handle("PUT")

    def do_POST(self) -> None:  # noqa: N802
        self._handle("POST")

    def do_DELETE(self) -> None:  # noqa: N802
        self._handle("DELETE")

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        log.info("%s %s", self.address_string(), format % args)

    def _handle(self, method: str) -> None:
        url = urlsplit(self.path)
        try:
            if url.path == "/health":
                return self._send(200, b"ok", "text/plain")
            self._authorize()
            found = _ROUTE.fullmatch(url.path)
            if found is None:
                raise NotFoundError("no such route")
            query: dict[str, list[str]] = parse_qs(url.query)
            workspace, part = found["id"], found["part"] or ""
            work = self.server.workspaces
            match (method, part):
                case ("PUT", ""):
                    hours: float = _number(query, "hours", 24.0, 0.01, MAX_HOURS)
                    work.create(workspace, self._upload(MAX_ARCHIVE_UPLOAD), hours)
                    self._send(204)
                case ("DELETE", ""):
                    work.delete(workspace)
                    self._send(204)
                case ("GET", "tree"):
                    entries = work.tree(workspace, base="base" in query)
                    self._json(200, {"entries": [{"path": e.path, "mode": e.mode, "sha": e.sha} for e in entries]})
                case ("GET", "files"):
                    self._send(200, work.read(workspace, _one(query, "path")), "application/octet-stream")
                case ("PUT", "files"):
                    work.write(workspace, _one(query, "path"), self._upload(MAX_FILE_BYTES).read())
                    self._send(204)
                case ("DELETE", "files"):
                    work.remove(workspace, _one(query, "path"))
                    self._send(204)
                case ("POST", "run"):
                    self._run(workspace)
                case _:
                    raise NotFoundError("no such route")
        except SandboxError as e:
            self._json(e.status, {"error": str(e)})
        except Exception as e:  # a bug here must answer, not hang the caller
            log.exception("%s %s failed", method, self.path)
            self._json(500, {"error": f"{type(e).__name__}: {e}"})

    def _run(self, workspace: str) -> None:
        try:
            asked: Any = json.loads(self._upload(MAX_JSON_BYTES).read() or b"{}")
        except ValueError:
            raise BadRequestError("the body must be JSON") from None
        if not isinstance(asked, dict):
            raise BadRequestError("the body must be a JSON object")
        argv, shell = asked.get("argv"), asked.get("shell")
        if (argv is None) == (shell is None):
            raise BadRequestError('give either "argv" (a list of strings) or "shell" (a string)')
        if shell is not None:
            if not isinstance(shell, str) or not shell.strip():
                raise BadRequestError('"shell" must be a command line')
            argv = ["/bin/sh", "-c", shell]
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
            raise BadRequestError('"argv" must be a list of strings, the command first')
        timeout = _bounded(asked.get("timeout", 600), "timeout", 1, MAX_TIMEOUT_SECONDS)
        output_kb = int(_bounded(asked.get("output_kb", 64), "output_kb", 1, MAX_OUTPUT_KB))
        done = self.server.workspaces.run(workspace, argv, timeout, output_kb)
        self._json(
            200,
            {
                "exit_code": done.exit_code,
                "timed_out": done.timed_out,
                "output": done.output,
                "truncated": done.truncated,
            },
        )

    def _authorize(self) -> None:
        header: str = self.headers.get("Authorization", "")
        given: str = header.removeprefix("Bearer ") if header.startswith("Bearer ") else ""
        if not hmac.compare_digest(given.encode(), self.server.token.encode()):
            raise _Unauthorized("missing or wrong bearer token")

    def _upload(self, limit: int) -> _Body:
        try:
            length: int = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise BadRequestError("Content-Length is required") from None
        if length < 0 or length > limit:
            raise TooLargeError(f"the body is {length} bytes: at most {limit} here")
        return _Body(self.rfile, length)

    def _json(self, status: int, body: object) -> None:
        self._send(status, json.dumps(body).encode(), "application/json")

    def _send(self, status: int, body: bytes = b"", content_type: str = "text/plain") -> None:
        self.send_response(status)
        if status != 204:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _Unauthorized(SandboxError):
    status = 401


def _one(query: dict[str, list[str]], key: str) -> str:
    values: list[str] = query.get(key, [])
    if len(values) != 1:
        raise BadRequestError(f"?{key}= is required, once")
    return values[0]


def _number(query: dict[str, list[str]], key: str, default: float, low: float, high: float) -> float:
    return _bounded(_one(query, key) if key in query else default, key, low, high)


def _bounded(value: object, name: str, low: float, high: float) -> float:
    try:
        number: float = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise BadRequestError(f"{name} must be a number") from None
    if not low <= number <= high:
        raise BadRequestError(f"{name} must be between {low:g} and {high:g}")
    return number
