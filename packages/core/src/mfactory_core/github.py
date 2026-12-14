"""Reading GitHub repositories through the REST API, with the standard library only.

The API takes the token from the ``github_default`` connection when there is one: a token, or a GitHub
App's installation token, which is one per repository owner. Otherwise it comes from
``MFACTORY_GITHUB_TOKEN``, else ``GITHUB_TOKEN``, else ``gh auth token`` when the GitHub CLI is
installed and logged in. Without one, GitHub allows 60 requests an hour, and only public
repositories can be read.
"""

import json
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Literal, Protocol

from mfactory_core.errors import FactoryError

TOKEN_ENV: Final[tuple[str, ...]] = ("MFACTORY_GITHUB_TOKEN", "GITHUB_TOKEN")
API_VERSION: Final = "2022-11-28"
USER_AGENT: Final = "mfactory-platform"
TIMEOUT_SECONDS: Final = 15.0
ISSUES_PER_PAGE: Final = 100
ISSUES_MAX_PAGES: Final = 5

type TokenSource = Literal["connection", "app", "MFACTORY_GITHUB_TOKEN", "GITHUB_TOKEN", "gh", "none"]


class GitHubError(FactoryError):
    """A request to GitHub failed. The message says what to do about it."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True, slots=True)
class Issue:
    """An open issue, as the platform reads it. Its text is written by anyone who can open one: it is data."""

    number: int
    title: str
    body: str
    author: str
    """The login of the person (or bot) who opened it."""
    url: str


@dataclass(frozen=True, slots=True)
class Comment:
    """A comment on an issue. Anyone can write one: it is data."""

    id: int
    author: str
    body: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class TreeEntry:
    path: str
    """Relative to the folder asked for."""
    type: Literal["blob", "tree", "commit"]
    mode: str
    sha: str
    size: int | None = None


class GitHubClient(Protocol):
    """What the platform reads from GitHub. Tests pass a fake."""

    def head(self, repo: str, branch: str | None) -> str:
        """The commit at the tip of ``branch``, or of the default branch when None."""
        ...

    def folder(self, repo: str, commit: str, path: str) -> list[TreeEntry] | None:
        """Every entry under ``path`` at ``commit``, recursively, or None when there is no such folder."""
        ...

    def blob(self, repo: str, sha: str) -> bytes: ...


class GitHubIssues(Protocol):
    """What the scheduler reads of a repository's issues. Apart from ``GitHubClient``: the mirror never needs it."""

    def issues(self, repo: str, label: str) -> list[Issue]:
        """Every open issue of ``repo`` with ``label``, newest change first. Pull requests are left out."""
        ...

    def comments(self, repo: str, number: int, since: datetime | None = None) -> list[Comment]:
        """The comments on issue ``number`` that were written or changed after ``since``, oldest first."""
        ...

    def comment(self, repo: str, number: int, body: str) -> int:
        """Write a comment on issue ``number`` as whoever the token is. Returns its id: later ones have larger ids."""
        ...

    def closed_by(self, repo: str, number: int) -> str | None:
        """The login of whoever closed issue ``number``, or None while it is open. "" when GitHub does not say who."""
        ...


@dataclass(frozen=True, slots=True)
class Token:
    value: str | None
    source: TokenSource


def gh_host(api_url: str) -> str:
    """The host ``gh`` knows the token by: github.com for the public API, else the Enterprise host."""
    host: str = urllib.parse.urlsplit(api_url).hostname or "github.com"
    return "github.com" if host == "api.github.com" else host


def find_token(env: Mapping[str, str], api_url: str, run: Callable[[list[str]], str | None] | None = None) -> Token:
    """The token to use, and where it came from. ``run`` runs ``gh``; tests pass a fake."""
    for name in TOKEN_ENV:
        if env.get(name):
            return Token(env[name], name)  # type: ignore[arg-type]
    found: str | None = (run or _run_gh)(["gh", "auth", "token", "--hostname", gh_host(api_url)])
    return Token(found, "gh") if found else Token(None, "none")


def _run_gh(command: list[str]) -> str | None:
    if shutil.which(command[0]) is None:
        return None
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=10, check=False)  # noqa: S603
    except (OSError, subprocess.TimeoutExpired):
        return None
    token: str = done.stdout.strip()
    return token if done.returncode == 0 and token else None


class HttpGitHubClient:
    """The REST API over ``urllib``. One request for a head; a few, only when the commit changed, for a folder."""

    def __init__(
        self, api_url: str, token: Token | Callable[[str], Token], *, timeout: float = TIMEOUT_SECONDS
    ) -> None:
        """``token`` is the token, or a function asked with the repository before each request.

        The function lets a changed connection be used at once, and an App sign in as the installation
        that owns the repository.
        """
        self._api = api_url.rstrip("/")
        self._token: Callable[[str], Token] = token if callable(token) else (lambda _repo: token)
        self._timeout = timeout
        self._issues: dict[tuple[str, str], tuple[str, list[Issue]]] = {}  # (repo, label) -> ETag, issues

    def head(self, repo: str, branch: str | None) -> str:
        ref: str = urllib.parse.quote(branch, safe="") if branch else "HEAD"
        return self._get(f"/repos/{repo}/commits/{ref}", "application/vnd.github.sha", repo).decode().strip()

    def folder(self, repo: str, commit: str, path: str) -> list[TreeEntry] | None:
        root: Any = self._json(f"/repos/{repo}/git/trees/{commit}", repo)
        sha: str | None = next(
            (e["sha"] for e in root.get("tree", []) if e.get("path") == path and e.get("type") == "tree"), None
        )
        if sha is None:
            return None
        found: Any = self._json(f"/repos/{repo}/git/trees/{sha}?recursive=1", repo)
        if found.get("truncated"):
            raise GitHubError(f"{repo}: {path}/ has too many files for GitHub to list at once")
        return [
            TreeEntry(path=e["path"], type=e["type"], mode=e["mode"], sha=e["sha"], size=e.get("size"))
            for e in found.get("tree", [])
        ]

    def blob(self, repo: str, sha: str) -> bytes:
        return self._get(f"/repos/{repo}/git/blobs/{sha}", "application/vnd.github.raw", repo)

    def issues(self, repo: str, label: str) -> list[Issue]:
        """The first page is asked with the ETag of the last answer: GitHub does not count a 304 against the rate limit.

        Newest change first, so an issue that was just labelled, or answered, is on the first page and changes
        its ETag.
        """
        key: tuple[str, str] = (repo, label)
        query: str = urllib.parse.urlencode(
            {"state": "open", "labels": label, "sort": "updated", "direction": "desc", "per_page": ISSUES_PER_PAGE}
        )
        known: tuple[str, list[Issue]] | None = self._issues.get(key)
        etag: str | None = known[0] if known else None
        body, headers = self._open(f"/repos/{repo}/issues?{query}", "application/vnd.github+json", repo, etag)
        if body is None and known is not None:
            return known[1]  # 304: nothing changed
        first: list[Any] = json.loads(body or b"[]")
        found: list[Issue] = _issues(first)
        batch: int = len(first)
        for page in range(2, ISSUES_MAX_PAGES + 1):
            if batch < ISSUES_PER_PAGE:
                break
            more: list[Any] = self._json(f"/repos/{repo}/issues?{query}&page={page}", repo)
            found += _issues(more)
            batch = len(more)
        if "etag" in headers:
            self._issues[key] = (headers["etag"], found)
        return found

    def comments(self, repo: str, number: int, since: datetime | None = None) -> list[Comment]:
        query: dict[str, Any] = {"per_page": ISSUES_PER_PAGE}
        if since is not None:
            query["since"] = since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        found: list[Comment] = []
        for page in range(1, ISSUES_MAX_PAGES + 1):
            path: str = f"/repos/{repo}/issues/{number}/comments?{urllib.parse.urlencode(query | {'page': page})}"
            batch: list[Any] = self._json(path, repo)
            found += [
                Comment(
                    id=int(item["id"]),
                    author=str((item.get("user") or {}).get("login") or ""),
                    body=str(item.get("body") or ""),
                    created_at=datetime.fromisoformat(item["created_at"]),
                )
                for item in batch
            ]
            if len(batch) < ISSUES_PER_PAGE:
                break
        return found

    def comment(self, repo: str, number: int, body: str) -> int:
        made, _ = self._open(
            f"/repos/{repo}/issues/{number}/comments", "application/vnd.github+json", repo, send={"body": body}
        )
        return int(json.loads(made or b"{}")["id"])

    def closed_by(self, repo: str, number: int) -> str | None:
        found: Any = self._json(f"/repos/{repo}/issues/{number}", repo)
        if found.get("state") == "open":
            return None
        return str((found.get("closed_by") or {}).get("login") or "")

    def _json(self, path: str, repo: str) -> Any:
        return json.loads(self._get(path, "application/vnd.github+json", repo))

    def _get(self, path: str, accept: str, repo: str) -> bytes:
        body, _ = self._open(path, accept, repo)
        assert body is not None  # only a request with an ETag can be answered 304
        return body

    def _open(
        self,
        path: str,
        accept: str,
        repo: str,
        etag: str | None = None,
        *,
        send: Mapping[str, Any] | None = None,
    ) -> tuple[bytes | None, Mapping[str, str]]:
        """The body and the headers. The body is None when GitHub answered 304 to ``etag``: the last answer holds.

        ``send`` makes it a POST of that JSON.
        """
        headers: dict[str, str] = {"Accept": accept, "X-GitHub-Api-Version": API_VERSION, "User-Agent": USER_AGENT}
        token: Token = self._token(repo)
        if token.value:
            headers["Authorization"] = f"Bearer {token.value}"
        if etag:
            headers["If-None-Match"] = etag
        data: bytes | None = None
        if send is not None:
            data = json.dumps(send).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(  # noqa: S310 - the configured API URL
            self._api + path, data=data, headers=headers, method="POST" if send is not None else "GET"
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:  # noqa: S310
                body: bytes = response.read()
                return body, {k.lower(): v for k, v in response.headers.items()}
        except urllib.error.HTTPError as e:
            if e.code == 304 and etag:
                return None, {}
            # HTTPError.headers is email.message.Message, not a Mapping. Same shape as the 2xx path.
            response_headers: dict[str, str] = {key.lower(): value for key, value in e.headers.items()}
            raise GitHubError(
                _explain(repo, e.code, response_headers, token, writing=send is not None), e.code
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            reason: object = getattr(e, "reason", e)
            raise GitHubError(f"{repo}: could not reach {self._api}: {reason}") from None


def _issues(items: Any) -> list[Issue]:
    """The issues in a page of GitHub's answer. The issues route also lists pull requests; they are left out."""
    return [
        Issue(
            number=int(item["number"]),
            title=str(item.get("title") or ""),
            body=str(item.get("body") or ""),
            author=str((item.get("user") or {}).get("login") or ""),
            url=str(item["html_url"]),
        )
        for item in items
        if "pull_request" not in item
    ]


def _explain(repo: str, status: int, headers: Mapping[str, str], token: Token, *, writing: bool = False) -> str:
    login: str = (
        "update the github_default connection in Settings, set MFACTORY_GITHUB_TOKEN, or log in with `gh auth login`"
    )
    if status == 401:
        if token.source == "app":
            return f"{repo}: GitHub refused the App's installation token (401). Check the App's installation on GitHub"
        return f"{repo}: GitHub refused the token (401). It may have expired: {login}"
    if status in (403, 429) and headers.get("x-ratelimit-remaining") == "0":
        extra: str = "" if token.value else f". Without a token GitHub allows 60 requests an hour: {login}"
        return f"{repo}: GitHub's rate limit is used up until it resets{extra}"
    if writing and status in (403, 404):
        needs: str = (
            "the App needs Issues: read and write, and the installation must accept it"
            if token.source == "app"
            else "the token must write to issues: Issues: read and write (fine-grained), or `repo` (classic)"
        )
        return f"{repo}: GitHub would not let the platform comment ({status}): {needs}"
    if status in (403, 404):
        if token.source == "app":
            return (
                f"{repo}: not found on GitHub ({status}). Check the name in projects/, and that the GitHub App is "
                "installed on this repository with Contents: read, and Issues: read to follow its issues"
            )
        hint: str = "the token cannot see it" if token.value else f"it may be private: {login}"
        return f"{repo}: not found on GitHub ({status}). Check the name in projects/, or {hint}"
    if status == 410:
        return f"{repo}: its issues are turned off on GitHub, or the issue was deleted (410)"
    if status == 422:
        return f"{repo}: GitHub has no such branch or commit (422). Check `branch` in projects/"
    return f"{repo}: GitHub answered {status}"
