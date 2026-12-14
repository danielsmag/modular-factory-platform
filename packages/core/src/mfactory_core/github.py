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
from typing import Any, Final, Literal, Protocol

from mfactory_core.errors import FactoryError

TOKEN_ENV: Final[tuple[str, ...]] = ("MFACTORY_GITHUB_TOKEN", "GITHUB_TOKEN")
API_VERSION: Final = "2022-11-28"
USER_AGENT: Final = "mfactory-platform"
TIMEOUT_SECONDS: Final = 15.0

type TokenSource = Literal["connection", "app", "MFACTORY_GITHUB_TOKEN", "GITHUB_TOKEN", "gh", "none"]


class GitHubError(FactoryError):
    """A request to GitHub failed. The message says what to do about it."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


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

    def _json(self, path: str, repo: str) -> Any:
        return json.loads(self._get(path, "application/vnd.github+json", repo))

    def _get(self, path: str, accept: str, repo: str) -> bytes:
        headers: dict[str, str] = {"Accept": accept, "X-GitHub-Api-Version": API_VERSION, "User-Agent": USER_AGENT}
        token: Token = self._token(repo)
        if token.value:
            headers["Authorization"] = f"Bearer {token.value}"
        request = urllib.request.Request(self._api + path, headers=headers)  # noqa: S310 - the configured API URL
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:  # noqa: S310
                body: bytes = response.read()
                return body
        except urllib.error.HTTPError as e:
            raise GitHubError(_explain(repo, e.code, e.headers, token), e.code) from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            reason: object = getattr(e, "reason", e)
            raise GitHubError(f"{repo}: could not reach {self._api}: {reason}") from None


def _explain(repo: str, status: int, headers: Mapping[str, str], token: Token) -> str:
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
    if status in (403, 404):
        if token.source == "app":
            return (
                f"{repo}: not found on GitHub ({status}). Check the name in projects/, and that the GitHub App is "
                "installed on this repository with Contents: read"
            )
        hint: str = "the token cannot see it" if token.value else f"it may be private: {login}"
        return f"{repo}: not found on GitHub ({status}). Check the name in projects/, or {hint}"
    if status == 422:
        return f"{repo}: GitHub has no such branch or commit (422). Check `branch` in projects/"
    return f"{repo}: GitHub answered {status}"
