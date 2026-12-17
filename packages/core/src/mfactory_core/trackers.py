"""What the Board's Jira and GitHub blocks show: a repository's open issues, Jira's boards and their cards.

``TrackerFeeds`` answers each block's route with plain data, read through a short cache so the open page does
not hammer a tracker. GitHub is read for the project's subscribed repository. Jira is one site, the
``jira_default`` connection's, for every project; the person picks which boards to see. A failure is an
answer too: it raises ``FactoryError`` and the page shows it in that block only.
"""

import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable
from typing import Any, Final

from mfactory_core.errors import FactoryError
from mfactory_core.github import GitHubIssueFeed, IssueDetail, OpenIssue
from mfactory_core.jira import BoardInfo, BoardView, Card, JiraBoards

# A link the page may follow: a web address, or a server on this machine such as a local Jira.
WEB_URL: Final = re.compile(r"https://\S+|http://(?:127\.0\.0\.1|localhost)(?::\d+)?(?:/\S*)?")
# How long a fresh read is reused when the page asks for one anyway.
FRESH_AFTER_SECONDS: Final = 5.0
ISSUES_SHOWN: Final = 200
NO_JIRA: Final = "Jira is not connected. Add a jira_default connection in Settings."


def web_url(value: object) -> str | None:
    return value if isinstance(value, str) and WEB_URL.fullmatch(value) else None


class FeedCache:
    """Answers reused for ``ttl`` seconds, and failures for ``error_ttl``.

    Each key has its own lock: a slow Jira board never holds up the GitHub list, and two requests for the
    same board wait for one read. When full, the entry used longest ago goes first.
    """

    def __init__(
        self, ttl: float, error_ttl: float, size: int = 64, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._ttl = ttl
        self._error_ttl = error_ttl
        self._size = size
        self._clock = clock
        self._entries: OrderedDict[Hashable, tuple[float, FactoryError | None, Any]] = OrderedDict()
        self._locks: dict[Hashable, threading.Lock] = {}
        self._guard = threading.Lock()

    def get(self, key: Hashable, load: Callable[[], Any], fresh: bool = False) -> Any:
        """The answer for ``key``, read again when it is old, or when ``fresh`` and it is over 5 s old."""
        with self._guard:
            lock: threading.Lock = self._locks.setdefault(key, threading.Lock())
        with lock:
            with self._guard:
                entry = self._entries.get(key)
                if entry is not None:
                    self._entries.move_to_end(key)
            if entry is not None:
                at, error, value = entry
                age: float = self._clock() - at
                if age < (self._error_ttl if error else self._ttl) and not (fresh and age >= FRESH_AFTER_SECONDS):
                    if error:
                        raise error
                    return value
            try:
                value = load()
            except FactoryError as e:
                self._keep(key, e, None)
                raise
            self._keep(key, None, value)
            return value

    def _keep(self, key: Hashable, error: FactoryError | None, value: Any) -> None:
        with self._guard:
            self._entries[key] = (self._clock(), error, value)
            self._entries.move_to_end(key)
            while len(self._entries) > self._size:
                self._entries.popitem(last=False)


class TrackerFeeds:
    """The three feed answers. It builds no client: they are passed in, and ``jira`` may have none."""

    def __init__(
        self,
        repo_of: Callable[[str], str],
        github: GitHubIssueFeed,
        jira: Callable[[], JiraBoards | None],
        *,
        cache: FeedCache | None = None,
        slow: FeedCache | None = None,
    ) -> None:
        """``repo_of`` gives a project's repository as ``owner/name``, or raises ProjectNotFoundError."""
        self._repo_of = repo_of
        self._github = github
        self._jira = jira
        self._cache = cache or FeedCache(ttl=60, error_ttl=15)
        self._slow = slow or FeedCache(ttl=600, error_ttl=15)  # who the account is changes rarely

    def github_issues(self, project: str, fresh: bool = False) -> dict[str, Any]:
        """The project's repository's open issues, most recently updated first, and who "me" is."""
        repo: str = self._repo_of(project)

        def load() -> dict[str, Any]:
            found: list[OpenIssue] = self._github.open_issues(repo, ISSUES_SHOWN + 1)
            return {
                "repo_url": web_url(f"https://github.com/{repo}"),
                "me": self._slow.get((repo, "me"), lambda: self._github.viewer(repo)),
                "issues": [_issue(issue) for issue in found[:ISSUES_SHOWN]],
                "truncated": len(found) > ISSUES_SHOWN,
            }

        found: dict[str, Any] = self._cache.get(("github", repo), load, fresh)
        return found

    def github_issue(self, project: str, number: int, fresh: bool = False) -> dict[str, Any]:
        """One issue of the project's repository with its comments, for the drawer a card opens."""
        repo: str = self._repo_of(project)

        def load() -> dict[str, Any]:
            return _issue_detail(self._github.issue(repo, number))

        found: dict[str, Any] = self._cache.get(("github", repo, number), load, fresh)
        return found

    def jira_boards(self, project: str, fresh: bool = False) -> dict[str, Any]:
        """The boards the account may see, for the board picker. ``me`` is its display name."""
        self._repo_of(project)  # an unknown project is a 404, whatever Jira says
        jira: JiraBoards | None = self._jira()
        if jira is None:
            return {"site": None, "configured": None, "boards": [], "note": NO_JIRA, "me": None, "assignees": []}

        def load() -> dict[str, Any]:
            found: list[BoardInfo] = jira.boards()
            return {
                "site": web_url(jira.site),
                "configured": None,
                "note": None,
                "me": jira.me(),
                "assignees": [],
                "boards": [
                    {
                        "id": b.id,
                        "name": b.name,
                        "type": b.type,
                        "project": b.project,
                        "url": _board_url(jira.site, b.id),
                    }
                    for b in found
                ],
            }

        found: dict[str, Any] = self._cache.get(("jira", "boards"), load, fresh)
        return found

    def jira_board(self, project: str, board_id: int, fresh: bool = False) -> dict[str, Any]:
        """One board's columns and cards."""
        self._repo_of(project)
        jira: JiraBoards | None = self._jira()
        if jira is None:
            return {"note": NO_JIRA}
        found: dict[str, Any] = self._cache.get(
            ("jira", "board", board_id), lambda: _view(jira, jira.board(board_id)), fresh
        )
        return found


def _issue(issue: OpenIssue) -> dict[str, Any]:
    return {
        "number": issue.number,
        "title": issue.title,
        "url": web_url(issue.url),
        "author": issue.author,
        "assignees": list(issue.assignees),
        "labels": list(issue.labels),
        "created_at": issue.created_at,
        "updated_at": issue.updated_at,
    }


def _issue_detail(issue: IssueDetail) -> dict[str, Any]:
    return {
        "number": issue.number,
        "title": issue.title,
        "url": web_url(issue.url),
        "author": issue.author,
        "labels": list(issue.labels),
        "created_at": issue.created_at,
        "updated_at": issue.updated_at,
        "body": issue.body,
        "comment_count": len(issue.comments),
        "comments": [
            {"author": c.author, "created_at": c.created_at.isoformat(), "body": c.body} for c in issue.comments
        ],
    }


def _board_url(site: str, board_id: int) -> str | None:
    return web_url(f"{site.rstrip('/')}/secure/RapidBoard.jspa?rapidView={board_id}")


def _view(jira: JiraBoards, view: BoardView) -> dict[str, Any]:
    site: str = jira.site
    return {
        "board": {"id": view.id, "name": view.name, "type": view.type, "url": _board_url(site, view.id)},
        "columns": [{"name": c.name, "cards": [_card(card) for card in c.cards]} for c in view.columns],
        "shown": view.shown,
        "total": view.total,
        "hidden": view.hidden,
        "truncated": view.truncated,
    }


def _card(card: Card) -> dict[str, Any]:
    return {
        "key": card.key,
        "title": card.title,
        "url": web_url(card.url),
        "status": card.status,
        "type": card.type,
        "priority": card.priority,
        "assignee": card.assignee,
        "labels": list(card.labels),
        "updated_at": card.updated_at,
    }
