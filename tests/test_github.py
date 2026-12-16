"""Following GitHub repositories: the REST client, the token, the factory/ copies, and the home's dashboard."""

import json
import threading
from collections.abc import Iterator, Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mfactory_api import build_app
from mfactory_core.github import GitHubError, TreeEntry, find_token, gh_host
from mfactory_core.home import init_home
from mfactory_core.mirror import RepoMirror

BROKEN_PIPE = "pipes:\n  typo:\n    extends: default\n    steps:\n      spec: { on: { DONE: biuld } }\n"
HOTFIX_PIPE = "pipes:\n  hotfix:\n    extends: default\n"


class FakeGitHub:
    """Repositories in memory: each branch points at a commit, each commit holds files by path."""

    def __init__(self) -> None:
        self.branches: dict[str, dict[str, str]] = {}  # repo -> branch ("HEAD" for the default) -> commit
        self.commits: dict[str, dict[str, bytes]] = {}
        self.calls: list[str] = []

    def push(self, repo: str, commit: str, files: Mapping[str, str | bytes], branch: str = "HEAD") -> None:
        self.branches.setdefault(repo, {})[branch] = commit
        self.commits[commit] = {p: v.encode() if isinstance(v, str) else v for p, v in files.items()}

    def head(self, repo: str, branch: str | None) -> str:
        self.calls.append(f"head {repo}")
        try:
            return self.branches[repo][branch or "HEAD"]
        except KeyError:
            raise GitHubError(f"{repo}: not found on GitHub (404)", 404) from None

    def folder(self, repo: str, commit: str, path: str) -> list[TreeEntry] | None:
        self.calls.append(f"folder {repo}")
        prefix: str = path + "/"
        found = [(p[len(prefix) :], data) for p, data in self.commits[commit].items() if p.startswith(prefix)]
        if not found:
            return None
        return [TreeEntry(p, "blob", "100644", f"{commit}:{path}/{p}", len(data)) for p, data in found]

    def blob(self, repo: str, sha: str) -> bytes:
        self.calls.append(f"blob {sha}")
        commit, path = sha.split(":", 1)
        return self.commits[commit][path]


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def github() -> FakeGitHub:
    return FakeGitHub()


# ---- The factory/ copies ---------------------------------------------------


def test_a_copy_is_downloaded_once_per_commit_and_the_head_asked_once_per_refresh(
    tmp_path: Path, github: FakeGitHub
) -> None:
    github.push("acme/web", "c1", {"factory/pipes/hotfix.yaml": HOTFIX_PIPE, "src/app.py": "print()"})
    clock = Clock()
    mirror = RepoMirror(github, tmp_path, clock=clock)

    first = mirror.get("acme/web", None, max_age=60)
    assert (first.root, first.commit) == (tmp_path / "acme/web/c1", "c1")
    assert sorted(p.relative_to(first.root).as_posix() for p in first.root.rglob("*") if p.is_file()) == [
        "factory/pipes/hotfix.yaml"
    ]
    assert mirror.get("acme/web", None, max_age=60) == first
    assert github.calls == ["head acme/web", "folder acme/web", "blob c1:factory/pipes/hotfix.yaml"]

    clock.now += 61
    mirror.get("acme/web", None, max_age=60)
    assert github.calls[-1] == "head acme/web"  # same commit: nothing downloaded again

    github.push("acme/web", "c2", {"factory/pipes/hotfix.yaml": BROKEN_PIPE})
    clock.now += 61
    second = mirror.get("acme/web", None, max_age=60)
    assert second.commit == "c2" and (second.root / "factory/pipes/hotfix.yaml").read_text() == BROKEN_PIPE
    assert not (tmp_path / "acme/web/c1").exists()  # the older copy is removed


# ---- The home's dashboard --------------------------------------------------


def make_home(tmp_path: Path, projects: str) -> Path:
    home: Path = tmp_path / "home"
    init_home(home)
    (home / "projects" / "example.yaml").unlink()
    (home / "projects" / "followed.yaml").write_text(projects)
    return home


FOLLOWED = """
projects:
  web:
    repo: acme/web
    tags: [frontend]
    teams: [acme/web]
    owners: [noa]
  api:
    repo: acme/api
    owners: [dana, yossi]
  gone:
    repo: acme/gone
  bare:
    repo: acme/bare
    branch: main
"""


# ---- The token -------------------------------------------------------------


def test_the_token_comes_from_the_variables_then_gh() -> None:
    asked: list[list[str]] = []

    def gh(command: list[str]) -> str | None:
        asked.append(command)
        return "gho_from_gh"

    assert (
        find_token({"MFACTORY_GITHUB_TOKEN": "a", "GITHUB_TOKEN": "b"}, "https://api.github.com", gh).source
        == "MFACTORY_GITHUB_TOKEN"
    )
    assert find_token({"GITHUB_TOKEN": "b"}, "https://api.github.com", gh).value == "b"
    assert asked == []
    token = find_token({}, "https://ghe.acme.io/api/v3", gh)
    assert (token.value, token.source) == ("gho_from_gh", "gh")
    assert asked == [["gh", "auth", "token", "--hostname", "ghe.acme.io"]]
    assert find_token({}, "https://api.github.com", lambda _: None).source == "none"
    assert gh_host("https://api.github.com") == "github.com"


# ---- The REST client, against a local server -------------------------------


class Server:
    """Answers the few REST routes the client uses, from a FakeGitHub, and keeps the requests it saw."""

    def __init__(self, github: FakeGitHub) -> None:
        self.github = github
        self.requests: list[tuple[str, dict[str, str]]] = []

    def answer(self, path: str) -> tuple[int, bytes, dict[str, str]]:
        parts = path.split("?")[0].strip("/").split("/")
        repo: str = f"{parts[1]}/{parts[2]}"
        if parts[3] == "commits":
            branch = None if parts[4] == "HEAD" else parts[4]
            try:
                return 200, self.github.head(repo, branch).encode(), {}
            except GitHubError:
                return 404, b"{}", {}
        if parts[3:5] == ["git", "trees"]:
            sha = parts[5]
            if sha in self.github.commits:  # the root tree of a commit: one entry per top-level folder
                tops = sorted({p.split("/")[0] for p in self.github.commits[sha] if "/" in p})
                tree = [{"path": t, "type": "tree", "mode": "040000", "sha": f"{sha}:{t}"} for t in tops]
            else:
                commit, top = sha.split(":")
                tree = [
                    {"path": e.path, "type": "blob", "mode": e.mode, "sha": e.sha, "size": e.size}
                    for e in self.github.folder(repo, commit, top) or []
                ]
            return 200, json.dumps({"tree": tree, "truncated": False}).encode(), {}
        if parts[3:5] == ["git", "blobs"]:
            return 200, self.github.blob(repo, "/".join(parts[5:])), {}
        return 404, b"{}", {}


@pytest.fixture
def server(github: FakeGitHub) -> Iterator[tuple[Server, str]]:
    state = Server(github)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the http.server name
            state.requests.append((self.path, dict(self.headers)))
            status, body, headers = state.answer(self.path)
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - keep test output quiet
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield state, f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def test_the_api_shows_each_followed_project_with_its_pipes_and_owners(
    server: tuple[Server, str], github: FakeGitHub, tmp_path: Path
) -> None:
    state, url = server
    home = make_home(tmp_path, FOLLOWED)
    (home / "platform.toml").write_text(f'schema = 1\n[github]\napi_url = "{url}"\n')
    github.push("acme/web", "w1", {"factory/pipes/hotfix.yaml": HOTFIX_PIPE})
    github.push("acme/api", "a1", {"factory/pipes/typo.yaml": BROKEN_PIPE})
    github.push("acme/bare", "b1", {"README.md": "no factory here"}, branch="main")
    app = build_app({"MFACTORY_HOME": str(home), "MFACTORY_GITHUB_TOKEN": "t0ken"})

    body = TestClient(app, base_url="http://127.0.0.1").get("/projects.json").json()
    assert body["problems"] == []
    web, api, gone, bare = body["projects"]
    assert (web["repo"], web["org"], web["tags"], web["teams"], web["owners"], web["commit"]) == (
        "acme/web",
        "acme",
        ["frontend"],
        ["acme/web"],
        ["noa"],
        "w1",
    )
    assert [p["name"] for p in web["pipelines"]["pipelines"]] == ["default", "hotfix"]
    assert api["owners"] == ["dana", "yossi"] and len(api["pipelines"]["problems"]) == 1
    assert gone["error"].startswith("acme/gone: not found on GitHub (404)")
    assert bare["notice"] is None  # no factory/ folder is the normal start, not a warning
    assert all(headers["Authorization"] == "Bearer t0ken" for _, headers in state.requests)
    assert (home / ".cache/repos/acme/api/a1/factory/pipes/typo.yaml").is_file()
