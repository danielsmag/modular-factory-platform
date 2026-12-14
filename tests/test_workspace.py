"""A workspace: GitHub's tarball into the sandbox, a command that changes the files, and the change back as a commit."""

import base64
import hashlib
import io
import json
import tarfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from mfactory_core.github import HttpGitHubClient, Token
from mfactory_sandbox import Workspaces, make_server
from mfactory_worker import SandboxClient, SandboxError, Workspace
from mfactory_worker.workspace import Change

SANDBOX_TOKEN = "s" * 32
FILES: dict[str, tuple[bytes, int]] = {
    "a.txt": (b"old\n", 0o644),
    "b.txt": (b"gone\n", 0o644),
    "run.sh": (b"#!/bin/sh\n", 0o644),
    ".gitignore": (b"node_modules/\n*.log\n", 0o644),
    "src/keep.py": (b"print(1)\n", 0o644),
}


def blob_id(data: bytes) -> str:
    """What ``git hash-object`` says of ``data``."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()  # noqa: S324


class FakeGitHub:
    """The routes a workspace uses, for acme/web: ``main`` is at commit ``c1``; its tarball redirects."""

    def __init__(self) -> None:
        self.url = ""
        self.calls: list[tuple[str, str, Any]] = []  # method, path, the JSON sent
        self.blobs: dict[str, bytes] = {}
        self.auth: dict[str, str | None] = {}  # path -> the Authorization header it came with

    def tarball(self) -> bytes:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
            top = tarfile.TarInfo("acme-web-c1")
            top.type, top.mode = tarfile.DIRTYPE, 0o755
            tar.addfile(top)
            for path, (data, mode) in FILES.items():
                member = tarfile.TarInfo(f"acme-web-c1/{path}")
                member.size, member.mode = len(data), mode
                tar.addfile(member, io.BytesIO(data))
        return buffer.getvalue()

    def answer(
        self, method: str, path: str, body: bytes, authorization: str | None
    ) -> tuple[int, bytes, dict[str, str]]:
        sent: Any = json.loads(body) if body else None
        self.calls.append((method, path, sent))
        self.auth[path] = authorization
        match (method, path.removeprefix("/repos/acme/web")):
            case ("GET", "/commits/main"):
                return 200, b"c1", {}
            case ("GET", "/git/commits/c1"):
                return 200, json.dumps({"tree": {"sha": "t1"}}).encode(), {}
            case ("GET", "/tarball/c1"):
                return 302, b"", {"Location": f"{self.url}/codeload/c1?token=short-lived"}
            case ("GET", "/codeload/c1?token=short-lived"):
                return 200, self.tarball(), {}
            case ("POST", "/git/blobs"):
                data = base64.b64decode(sent["content"])
                self.blobs[blob_id(data)] = data
                return 201, json.dumps({"sha": blob_id(data)}).encode(), {}
            case ("POST", "/git/trees"):
                return 201, json.dumps({"sha": "t2"}).encode(), {}
            case ("POST", "/git/commits"):
                return 201, json.dumps({"sha": "c2"}).encode(), {}
            case ("GET", "/git/ref/heads/factory/web-1"):
                return 404, json.dumps({"message": "Not Found"}).encode(), {}
            case ("POST", "/git/refs"):
                return 201, b"{}", {}
        return 404, b"{}", {}

    def sent(self, method: str, suffix: str) -> Any:
        return next(sent for m, path, sent in self.calls if m == method and path.endswith(suffix))


@contextmanager
def serving(server: ThreadingHTTPServer) -> Iterator[str]:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def fake_github_server(github: FakeGitHub) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def _answer(self, method: str) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            status, payload, headers = github.answer(method, self.path, body, self.headers.get("Authorization"))
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:  # noqa: N802 - the http.server names
            self._answer("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._answer("POST")

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - keep test output quiet
            pass

    return ThreadingHTTPServer(("127.0.0.1", 0), Handler)


def test_a_workspace_round_trips_through_the_sandbox(tmp_path: Path) -> None:
    github = FakeGitHub()
    # The sandbox in the mode for an unprivileged process: one Unix user for every workspace, commands without limits.
    sandbox_server = make_server(Workspaces(tmp_path / "workspaces", isolate=False), SANDBOX_TOKEN, "127.0.0.1", 0)
    with serving(fake_github_server(github)) as github_url, serving(sandbox_server) as sandbox_url:
        github.url = github_url
        sandbox = SandboxClient(sandbox_url, SANDBOX_TOKEN)
        api = HttpGitHubClient(github_url, Token("ghp_test", "MFACTORY_GITHUB_TOKEN"))
        workspace = Workspace.open(sandbox, api, "acme/web", "main", "job-1")

        # The token went to GitHub's API, and not to the address the tarball redirected to.
        assert workspace.commit_id == "c1" and workspace.changes() == []
        assert github.auth["/repos/acme/web/tarball/c1"] == "Bearer ghp_test"
        assert github.auth["/codeload/c1?token=short-lived"] is None

        # A command edits one file, deletes another, makes one executable, adds files and a symlink, and leaves
        # what a .gitignore names. Files go in and out by the API as well, and cannot leave the workspace.
        done = workspace.run(
            "echo new > a.txt && rm b.txt && chmod +x run.sh && mkdir -p src node_modules && echo hi > src/new.py"
            " && echo x > node_modules/dep.js && echo noise > debug.log && ln -s /etc/hosts hosts-link"
        )
        assert (done.exit_code, done.timed_out) == (0, False)
        assert workspace.run("echo oops; exit 3").exit_code == 3
        workspace.write("docs/notes.md", b"# Notes\n")
        assert workspace.read("docs/notes.md") == b"# Notes\n"
        assert workspace.read("hosts-link") == b"/etc/hosts"  # the link's target, not what it points at
        with pytest.raises(SandboxError, match="not a path inside the workspace"):
            workspace.read("../../etc/passwd")
        assert workspace.changes() == [
            Change("a.txt", "changed", "100644", blob_id(b"new\n")),
            Change("b.txt", "deleted", "100644", None),
            Change("docs/notes.md", "added", "100644", blob_id(b"# Notes\n")),
            Change("hosts-link", "added", "120000", blob_id(b"/etc/hosts")),
            Change("run.sh", "changed", "100755", blob_id(b"#!/bin/sh\n")),
            Change("src/new.py", "added", "100644", blob_id(b"hi\n")),
        ]

        # The commit: blobs for what is new, a tree on the base tree, a commit on the base commit, and a new branch.
        assert workspace.commit("factory/web-1", "Change a, drop b") == "c2"
        assert github.sent("POST", "/git/trees") == {
            "base_tree": "t1",
            "tree": [
                {"path": "a.txt", "mode": "100644", "type": "blob", "sha": blob_id(b"new\n")},
                {"path": "b.txt", "mode": "100644", "type": "blob", "sha": None},
                {"path": "docs/notes.md", "mode": "100644", "type": "blob", "sha": blob_id(b"# Notes\n")},
                {"path": "hosts-link", "mode": "120000", "type": "blob", "sha": blob_id(b"/etc/hosts")},
                {"path": "run.sh", "mode": "100755", "type": "blob", "sha": blob_id(b"#!/bin/sh\n")},
                {"path": "src/new.py", "mode": "100644", "type": "blob", "sha": blob_id(b"hi\n")},
            ],
        }
        assert github.blobs[blob_id(b"new\n")] == b"new\n" and len(github.blobs) == 5
        assert github.sent("POST", "/git/commits") == {"message": "Change a, drop b", "tree": "t2", "parents": ["c1"]}
        assert github.sent("POST", "/git/refs") == {"ref": "refs/heads/factory/web-1", "sha": "c2"}

        workspace.close()
        with pytest.raises(SandboxError, match="no workspace job-1"):
            sandbox.tree("job-1")
        with pytest.raises(SandboxError, match="refused the token"):
            SandboxClient(sandbox_url, "wrong" * 8).tree("job-1")
