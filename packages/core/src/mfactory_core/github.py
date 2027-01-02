"""Reading and writing GitHub repositories through the REST API, with the standard library only.

The API takes the token from the ``github_default`` connection when there is one: a token, or a GitHub
App's installation token, which is one per repository owner. Otherwise it comes from
``MFACTORY_GITHUB_TOKEN``, else ``GITHUB_TOKEN``, else ``gh auth token`` when the GitHub CLI is
installed and logged in. Without one, GitHub allows 60 requests an hour, and only public
repositories can be read.
"""

import base64
import json
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, BinaryIO, Final, Literal, Protocol

from mfactory_core.errors import FactoryError

TOKEN_ENV: Final[tuple[str, ...]] = ("MFACTORY_GITHUB_TOKEN", "GITHUB_TOKEN")
API_VERSION: Final = "2022-11-28"
USER_AGENT: Final = "mfactory-platform"
TIMEOUT_SECONDS: Final = 15.0
ISSUES_PER_PAGE: Final = 100
ISSUES_MAX_PAGES: Final = 5
TARBALL_TIMEOUT_SECONDS: Final = 300.0
TARBALL_MAX_BYTES: Final = 1024**3
CHECKS_PER_PAGE: Final = 100
CHECKS_MAX_PAGES: Final = 10
LOG_TAIL_CHARS: Final = 16_000
"""How much of a failed check's log is kept, from its end: the next agent reads it."""
_ACTIONS_JOB: Final = re.compile(r"/actions/runs/\d+/job/(\d+)")
_LOG_TIME: Final = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ?", re.MULTILINE)
_LOG_ERROR: Final = "##[error]"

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
class OpenIssue:
    """An open issue as the dashboard lists it. Its text is written by anyone who can open one: it is data."""

    number: int
    title: str
    url: str
    author: str | None
    assignees: tuple[str, ...]
    labels: tuple[str, ...]
    created_at: str | None
    updated_at: str | None


@dataclass(frozen=True, slots=True)
class IssueDetail:
    """One issue with its comments, as the dashboard's drawer shows it. Anyone can write the text: it is data."""

    number: int
    title: str
    url: str
    author: str | None
    labels: tuple[str, ...]
    created_at: str | None
    updated_at: str | None
    body: str
    comments: tuple[Comment, ...]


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
class PullRequest:
    number: int
    url: str
    """Its address on GitHub, for a person to open."""


@dataclass(frozen=True, slots=True)
class PullState:
    """Whether a pull request is still open, and if not, whether it was merged."""

    open: bool
    merged: bool
    merged_by: str = ""
    """The login of whoever merged it. Empty while it is not merged, or when GitHub does not say."""


type CheckState = Literal["pending", "passed", "failed", "unclear"]
"""``unclear``: it ended, and did not say whether the code is good: it was cancelled, or a person must allow it."""


@dataclass(frozen=True, slots=True)
class CommitCheck:
    """What one check of the repository's CI says about a commit."""

    name: str
    state: CheckState
    url: str = ""
    """Its page, for a person to open. Empty when GitHub gives none."""
    said: str = ""
    """GitHub's own word for how it ended, such as ``timed_out``. Empty while it is pending."""


@dataclass(frozen=True, slots=True)
class NewTreeEntry:
    """A file of a tree to make, on top of a base tree."""

    path: str
    mode: str
    """``100644``, ``100755`` or ``120000`` (a symlink)."""
    sha: str | None
    """The blob's id, or None to delete the file."""


class GitHubContents(Protocol):
    """What the worker does to a repository's files: take a snapshot, and commit a change through the Git Data API.

    There is no git and no checkout: nothing in the repository, its hooks or its ``.git/config`` ever runs. Commits
    made through the API with a GitHub App's token are signed by GitHub.
    """

    def head(self, repo: str, branch: str | None) -> str:
        """The commit at the tip of ``branch`` (or a commit's own id), or of the default branch when None."""
        ...

    def default_branch(self, repo: str) -> str:
        """The name of the repository's default branch."""
        ...

    def is_private(self, repo: str) -> bool:
        """False when anyone can read the repository, its issues and its pull requests."""
        ...

    def tarball(self, repo: str, commit: str, out: BinaryIO) -> None:
        """Write ``commit``'s files to ``out`` as a ``.tar.gz`` under one top folder. Submodules and LFS files are
        left out.
        """
        ...

    def blob(self, repo: str, sha: str) -> bytes:
        """A file's content by its git blob id."""
        ...

    def commit_tree(self, repo: str, commit: str) -> str:
        """The id of ``commit``'s root tree."""
        ...

    def create_blob(self, repo: str, content: bytes) -> str: ...

    def create_tree(self, repo: str, base_tree: str, entries: Sequence[NewTreeEntry]) -> str:
        """A tree that is ``base_tree`` with ``entries`` put over it: added, replaced, or deleted (``sha=None``)."""
        ...

    def create_commit(self, repo: str, message: str, tree: str, parents: Sequence[str]) -> str: ...

    def ref(self, repo: str, branch: str) -> str | None:
        """The commit ``branch`` points at, or None when there is no such branch."""
        ...

    def create_ref(self, repo: str, branch: str, commit: str) -> None: ...

    def update_ref(self, repo: str, branch: str, commit: str) -> None:
        """Move ``branch`` to ``commit``, which must be a fast-forward. Raises GitHubError (422) when it is not."""
        ...

    def compare_diff(self, repo: str, base: str, head: str) -> str:
        """What ``head`` changes since it left ``base`` (each a branch or a commit), as a unified diff.

        It is the diff of a pull request from ``head`` into ``base``.
        """
        ...


class GitHubPulls(Protocol):
    """What the worker does with pull requests."""

    def create_pull(self, repo: str, *, head: str, base: str, title: str, body: str, draft: bool) -> PullRequest:
        """Open a pull request from branch ``head`` into branch ``base``."""
        ...


class GitHubChecks(Protocol):
    """What the worker reads of a commit's CI."""

    def commit_checks(self, repo: str, commit: str) -> list[CommitCheck]:
        """Every check GitHub shows on ``commit``: check runs and commit statuses. None at all is an empty list."""
        ...

    def check_log(self, repo: str, check: CommitCheck) -> str | None:
        """The end of the log of a GitHub Actions check. None for another check, or when the token may not read it.

        The repository's own code wrote it: it is data.
        """
        ...


class GitHubPullState(Protocol):
    """What the scheduler reads of a job's pull request."""

    def pull_state(self, repo: str, number: int) -> PullState:
        """Whether pull request ``number`` is open, merged, or closed without merging."""
        ...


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

    def labels(self, repo: str, number: int) -> list[str]:
        """The names of the labels on issue ``number``."""
        ...

    def remove_label(self, repo: str, number: int, label: str) -> None:
        """Take ``label`` off issue ``number``. One that is not on it is left alone."""
        ...

    def add_label(self, repo: str, number: int, label: str) -> None:
        """Put ``label`` on issue ``number``. GitHub makes a label the repository does not have, and adding one the
        issue already has changes nothing."""
        ...

    def closed_by(self, repo: str, number: int) -> str | None:
        """The login of whoever closed issue ``number``, or None while it is open. "" when GitHub does not say who."""
        ...

    def can_push(self, repo: str, login: str) -> bool:
        """True when ``login`` can push to ``repo`` (write, maintain or admin): a maintainer, who may answer for one."""
        ...


class GitHubIssueFeed(Protocol):
    """What the dashboard's GitHub block reads of a repository. Apart from ``GitHubIssues``: it is not a job's."""

    def open_issues(self, repo: str, limit: int) -> list[OpenIssue]:
        """Up to ``limit`` open issues of ``repo``, most recently updated first. Pull requests are left out."""
        ...

    def issue(self, repo: str, number: int) -> IssueDetail:
        """Issue ``number`` of ``repo`` with its comments, oldest first. Raises GitHubError when there is none."""
        ...

    def viewer(self, repo: str) -> str | None:
        """The login the token belongs to, or None when GitHub does not say (an App's token is no user)."""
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

    def open_issues(self, repo: str, limit: int) -> list[OpenIssue]:
        query: str = urllib.parse.urlencode(
            {"state": "open", "sort": "updated", "direction": "desc", "per_page": ISSUES_PER_PAGE}
        )
        found: list[OpenIssue] = []
        for page in range(1, ISSUES_MAX_PAGES + 1):
            batch: list[Any] = self._json(f"/repos/{repo}/issues?{query}&page={page}", repo)
            found += _open_issues(batch)
            if len(batch) < ISSUES_PER_PAGE or len(found) >= limit:
                break
        return found[:limit]

    def issue(self, repo: str, number: int) -> IssueDetail:
        found: Any = self._json(f"/repos/{repo}/issues/{number}", repo)
        return IssueDetail(
            number=int(found["number"]),
            title=str(found.get("title") or ""),
            url=str(found["html_url"]),
            author=_login(found.get("user")),
            labels=_label_names(found),
            created_at=found.get("created_at"),
            updated_at=found.get("updated_at"),
            body=str(found.get("body") or ""),
            comments=tuple(self.comments(repo, number)),
        )

    def viewer(self, repo: str) -> str | None:
        try:
            found: Any = self._json("/user", repo)
        except GitHubError:
            return None
        login: Any = found.get("login") if isinstance(found, dict) else None
        return login if isinstance(login, str) and login else None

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

    def labels(self, repo: str, number: int) -> list[str]:
        found: Any = self._json(f"/repos/{repo}/issues/{number}/labels?per_page=100", repo)
        return [str(label["name"]) for label in found]

    def remove_label(self, repo: str, number: int, label: str) -> None:
        path: str = f"/repos/{repo}/issues/{number}/labels/{urllib.parse.quote(label, safe='')}"
        try:
            self._open(path, "application/vnd.github+json", repo, method="DELETE")
        except GitHubError as e:
            if e.status != 404:  # someone else took it off
                raise

    def add_label(self, repo: str, number: int, label: str) -> None:
        self._open(
            f"/repos/{repo}/issues/{number}/labels", "application/vnd.github+json", repo, send={"labels": [label]}
        )

    def can_push(self, repo: str, login: str) -> bool:
        try:
            found: Any = self._json(f"/repos/{repo}/collaborators/{urllib.parse.quote(login)}/permission", repo)
        except GitHubError as e:
            if e.status == 404:  # not a collaborator
                return False
            raise
        return str(found.get("permission") or "") in ("admin", "write")  # GitHub says write for maintain

    def closed_by(self, repo: str, number: int) -> str | None:
        found: Any = self._json(f"/repos/{repo}/issues/{number}", repo)
        if found.get("state") == "open":
            return None
        return str((found.get("closed_by") or {}).get("login") or "")

    def tarball(self, repo: str, commit: str, out: BinaryIO) -> None:
        self._download(f"/repos/{repo}/tarball/{commit}", repo, out, f"the tarball of {commit}")

    def default_branch(self, repo: str) -> str:
        found: Any = self._json(f"/repos/{repo}", repo)
        return str(found["default_branch"])

    def is_private(self, repo: str) -> bool:
        found: Any = self._json(f"/repos/{repo}", repo)
        return found.get("private") is True

    def commit_tree(self, repo: str, commit: str) -> str:
        found: Any = self._json(f"/repos/{repo}/git/commits/{commit}", repo)
        return str(found["tree"]["sha"])

    def compare_diff(self, repo: str, base: str, head: str) -> str:
        both: str = f"{urllib.parse.quote(base, safe='')}...{urllib.parse.quote(head, safe='')}"
        diff: bytes = self._get(f"/repos/{repo}/compare/{both}", "application/vnd.github.diff", repo)
        return diff.decode("utf-8", "replace")

    def pull_state(self, repo: str, number: int) -> PullState:
        found: Any = self._json(f"/repos/{repo}/pulls/{number}", repo)
        return PullState(found.get("state") == "open", bool(found.get("merged")), _login(found.get("merged_by")) or "")

    def commit_checks(self, repo: str, commit: str) -> list[CommitCheck]:
        """Check suites are read too. A job of a workflow that waits for another (``needs``) has no check run yet, and
        only its suite says that the workflow goes on.
        """
        at: str = f"/repos/{repo}/commits/{commit}"
        runs: list[Any] = self._pages(f"{at}/check-runs", "check_runs", repo)
        suites: list[Any] = self._pages(f"{at}/check-suites", "check_suites", repo)
        statuses: list[Any] = self._pages(f"{at}/status", "statuses", repo)
        return [
            *(_check(str(r["name"]), r, str(r.get("html_url") or "")) for r in runs),
            *_suite_checks(suites, runs),
            *(_status_check(status) for status in statuses),
        ]

    def check_log(self, repo: str, check: CommitCheck) -> str | None:
        found: re.Match[str] | None = _ACTIONS_JOB.search(check.url)
        if found is None:
            return None
        with tempfile.TemporaryFile() as log:
            try:
                self._download(f"/repos/{repo}/actions/jobs/{found[1]}/logs", repo, log, f"the log of {check.name}")
            except GitHubError:  # the log is a help, not the result: the check's link is there without it
                return None
            log.seek(0)
            text: str = _LOG_TIME.sub("", log.read().decode("utf-8", "replace"))
        # After the error come the steps that clean up, which say nothing about it.
        error: int = text.rfind(_LOG_ERROR)
        if error >= 0:
            end: int = text.find("\n", error)
            text = text if end < 0 else text[:end]
        return text[-LOG_TAIL_CHARS:].strip()

    def _pages(self, path: str, key: str, repo: str) -> list[Any]:
        """Every entry under ``key`` of a paged answer about a commit's checks."""
        found: list[Any] = []
        for page in range(1, CHECKS_MAX_PAGES + 1):
            body, _ = self._open(
                f"{path}?per_page={CHECKS_PER_PAGE}&page={page}", "application/vnd.github+json", repo, area="checks"
            )
            batch: list[Any] = json.loads(body or b"{}").get(key) or []
            found += batch
            if len(batch) < CHECKS_PER_PAGE:
                break
        return found

    def create_pull(self, repo: str, *, head: str, base: str, title: str, body: str, draft: bool) -> PullRequest:
        made, _ = self._open(
            f"/repos/{repo}/pulls",
            "application/vnd.github+json",
            repo,
            send={"title": title, "head": head, "base": base, "body": body, "draft": draft},
            area="pulls",
        )
        found: Any = json.loads(made or b"{}")
        return PullRequest(int(found["number"]), str(found["html_url"]))

    def create_blob(self, repo: str, content: bytes) -> str:
        return self._create(repo, "blobs", {"content": base64.b64encode(content).decode(), "encoding": "base64"})

    def create_tree(self, repo: str, base_tree: str, entries: Sequence[NewTreeEntry]) -> str:
        tree: list[dict[str, Any]] = [{"path": e.path, "mode": e.mode, "type": "blob", "sha": e.sha} for e in entries]
        return self._create(repo, "trees", {"base_tree": base_tree, "tree": tree})

    def create_commit(self, repo: str, message: str, tree: str, parents: Sequence[str]) -> str:
        return self._create(repo, "commits", {"message": message, "tree": tree, "parents": list(parents)})

    def ref(self, repo: str, branch: str) -> str | None:
        try:
            found: Any = self._json(f"/repos/{repo}/git/ref/heads/{urllib.parse.quote(branch, safe='/')}", repo)
        except GitHubError as e:
            if e.status == 404:
                return None
            raise
        return str(found["object"]["sha"])

    def create_ref(self, repo: str, branch: str, commit: str) -> None:
        self._create(repo, "refs", {"ref": f"refs/heads/{branch}", "sha": commit})

    def update_ref(self, repo: str, branch: str, commit: str) -> None:
        self._open(
            f"/repos/{repo}/git/refs/heads/{urllib.parse.quote(branch, safe='/')}",
            "application/vnd.github+json",
            repo,
            send={"sha": commit, "force": False},
            method="PATCH",
            area="contents",
        )

    def _download(self, path: str, repo: str, out: BinaryIO, what: str) -> None:
        """Write a file GitHub serves from elsewhere to ``out``.

        GitHub redirects to a short-lived address on another host, which carries its own credentials: the token goes
        to GitHub's API only, and the address is fetched without it.
        """
        token: Token = self._token(repo)
        asked = urllib.request.Request(  # noqa: S310 - the configured API URL
            self._api + path, headers=self._headers("application/vnd.github+json", token)
        )
        try:
            try:
                with _NO_REDIRECT.open(asked, timeout=self._timeout) as response:
                    return _copy(response, out, f"{repo}: {what}")
            except urllib.error.HTTPError as e:
                location: str | None = e.headers.get("Location")
                if e.code not in (301, 302, 307, 308) or not location:
                    raise
            fetched = urllib.request.Request(  # noqa: S310
                urllib.parse.urljoin(asked.full_url, location), headers={"User-Agent": USER_AGENT}
            )
            with urllib.request.urlopen(fetched, timeout=TARBALL_TIMEOUT_SECONDS) as response:  # noqa: S310
                _copy(response, out, f"{repo}: {what}")
        except urllib.error.HTTPError as e:
            headers: dict[str, str] = {key.lower(): value for key, value in e.headers.items()}
            raise GitHubError(_explain(repo, e.code, headers, token), e.code) from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise GitHubError(f"{repo}: could not download {what}: {getattr(e, 'reason', e)}") from None

    def _create(self, repo: str, kind: str, send: Mapping[str, Any]) -> str:
        """POST to ``git/<kind>``. The new object's id; a ref has none, and gives ""."""
        made, _ = self._open(
            f"/repos/{repo}/git/{kind}", "application/vnd.github+json", repo, send=send, area="contents"
        )
        return str(json.loads(made or b"{}").get("sha", ""))

    def _json(self, path: str, repo: str) -> Any:
        return json.loads(self._get(path, "application/vnd.github+json", repo))

    @staticmethod
    def _headers(accept: str, token: Token) -> dict[str, str]:
        headers: dict[str, str] = {"Accept": accept, "X-GitHub-Api-Version": API_VERSION, "User-Agent": USER_AGENT}
        if token.value:
            headers["Authorization"] = f"Bearer {token.value}"
        return headers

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
        method: str | None = None,
        area: Literal["issues", "contents", "pulls", "checks"] = "issues",
    ) -> tuple[bytes | None, Mapping[str, str]]:
        """The body and the headers. The body is None when GitHub answered 304 to ``etag``: the last answer holds.

        ``send`` makes it a POST of that JSON, or ``method`` (PATCH). ``area`` is what a refused write needed;
        ``checks`` is only read, and a refusal says what that needs.
        """
        token: Token = self._token(repo)
        headers: dict[str, str] = self._headers(accept, token)
        if etag:
            headers["If-None-Match"] = etag
        data: bytes | None = None
        if send is not None:
            data = json.dumps(send).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(  # noqa: S310 - the configured API URL
            self._api + path, data=data, headers=headers, method=method or ("POST" if send is not None else "GET")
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
                _explain(
                    repo,
                    e.code,
                    response_headers,
                    token,
                    area=area if send is not None or area == "checks" else None,
                    said=_said(e),
                ),
                e.code,
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            reason: object = getattr(e, "reason", e)
            raise GitHubError(f"{repo}: could not reach {self._api}: {reason}") from None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Answers a redirect with its own HTTPError, so the caller sees where it points."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_NO_REDIRECT: Final = urllib.request.build_opener(_NoRedirect)


def _copy(response: Any, out: BinaryIO, what: str) -> None:
    """Write a download to ``out``, up to ``TARBALL_MAX_BYTES``."""
    size: int = 0
    while chunk := response.read(1024 * 1024):
        size += len(chunk)
        if size > TARBALL_MAX_BYTES:
            raise GitHubError(f"{what} is over {TARBALL_MAX_BYTES >> 20} MiB")
        out.write(chunk)


def _said(error: urllib.error.HTTPError) -> str:
    """The ``message`` GitHub gave with an error, or ""."""
    try:
        return str(json.loads(error.read()).get("message") or "")
    except (ValueError, AttributeError, OSError):
        return ""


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


_PASSED: Final[frozenset[str]] = frozenset({"success", "neutral", "skipped"})
_FAILED: Final[frozenset[str]] = frozenset({"failure", "error", "timed_out", "startup_failure"})


def _check(name: str, item: Any, url: str = "") -> CommitCheck:
    """A check run or a suite, by its ``status`` and ``conclusion``."""
    said: str = str(item.get("conclusion") or "")
    if item.get("status") != "completed":
        return CommitCheck(name, "pending", url)
    state: CheckState = "passed" if said in _PASSED else "failed" if said in _FAILED else "unclear"
    return CommitCheck(name, state, url, said)


def _suite_checks(suites: Sequence[Any], runs: Sequence[Any]) -> list[CommitCheck]:
    """What the suites say that their check runs do not: that more runs are to come, or that none could start.

    An app that is installed and checks nothing leaves a suite that is queued for good, with no runs: it is left out.
    """
    going: set[Any] = {(run.get("check_suite") or {}).get("id") for run in runs if run.get("status") != "completed"}
    found: list[CommitCheck] = []
    for suite in suites:
        check: CommitCheck = _check(str((suite.get("app") or {}).get("name") or "checks"), suite)
        if suite.get("latest_check_runs_count"):
            if check.state == "pending" and suite.get("id") not in going:
                found.append(check)
        elif check.state in ("failed", "unclear"):
            found.append(check)
    return found


def _status_check(item: Any) -> CommitCheck:
    """A commit status, which older CI systems write in place of a check run."""
    said: str = str(item.get("state") or "")
    state: CheckState = "pending" if said == "pending" else "passed" if said in _PASSED else "failed"
    return CommitCheck(str(item.get("context") or "status"), state, str(item.get("target_url") or ""), said)


def _login(value: Any) -> str | None:
    login: Any = value.get("login") if isinstance(value, dict) else None
    return login if isinstance(login, str) and login else None


def _label_names(item: Any) -> tuple[str, ...]:
    return tuple(
        str(label["name"]) for label in item.get("labels") or [] if isinstance(label, dict) and label.get("name")
    )


def _open_issues(items: Any) -> list[OpenIssue]:
    """The issues in a page of GitHub's answer, without the pull requests the issues route also lists."""
    return [
        OpenIssue(
            number=int(item["number"]),
            title=str(item.get("title") or ""),
            url=str(item["html_url"]),
            author=_login(item.get("user")),
            assignees=tuple(login for login in map(_login, item.get("assignees") or []) if login),
            labels=_label_names(item),
            created_at=item.get("created_at"),
            updated_at=item.get("updated_at"),
        )
        for item in items
        if "pull_request" not in item
    ]


def _explain(
    repo: str,
    status: int,
    headers: Mapping[str, str],
    token: Token,
    *,
    area: Literal["issues", "contents", "pulls", "checks"] | None = None,
    said: str = "",
) -> str:
    login: str = (
        "update the github_default connection in Settings, set MFACTORY_GITHUB_TOKEN, or log in with `gh auth login`"
    )
    if status == 401:
        if token.source == "app":
            return f"{repo}: GitHub refused the App's installation token (401). Check the App's installation on GitHub"
        if token.source == "connection":  # the environment and `gh` are not what this token came from
            return (
                f"{repo}: GitHub refused the token (401). It may have expired: update the GitHub connection "
                "in Settings (the one this repository's project names, else github_default)"
            )
        return f"{repo}: GitHub refused the token (401). It may have expired: {login}"
    if status in (403, 429) and headers.get("x-ratelimit-remaining") == "0":
        extra: str = "" if token.value else f". Without a token GitHub allows 60 requests an hour: {login}"
        return f"{repo}: GitHub's rate limit is used up until it resets{extra}"
    if area == "contents" and status in (403, 404):
        wanted: str = (
            "the App needs Contents: read and write (and Workflows: write to change .github/workflows/), "
            "and the installation must accept it"
            if token.source == "app"
            else "the token must write to contents: Contents: read and write (fine-grained), or `repo` (classic)"
        )
        return f"{repo}: GitHub would not let the platform commit ({status}): {wanted}"
    if area == "checks" and status in (403, 404):
        wanted = (
            "the App needs Checks: read and Commit statuses: read, and the installation must accept them"
            if token.source == "app"
            else "the token must read them: Checks: read and Commit statuses: read, or `repo` (classic)"
        )
        return f"{repo}: GitHub would not let the platform read the commit's checks ({status}): {wanted}"
    if area == "pulls" and status in (403, 404):
        wanted = (
            "the App needs Pull requests: read and write, and the installation must accept it"
            if token.source == "app"
            else "the token must write to pull requests: Pull requests: read and write, or `repo` (classic)"
        )
        return f"{repo}: GitHub would not let the platform open a pull request ({status}): {wanted}"
    if area in ("contents", "pulls") and status in (409, 422):
        return f"{repo}: GitHub refused the change ({status}): {said or 'it was not accepted'}"
    if area == "issues" and status in (403, 404):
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
