"""Reading Jira Cloud boards and tickets through the REST API, with the standard library only.

The account comes from the ``jira_default`` connection (``JiraAccess``). Its email and token go to the
configured site only, in the Authorization header, and never into an error message. A redirect is an
error, not somewhere to send them.
"""

import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Protocol

from mfactory_core.adf import from_markdown, to_text
from mfactory_core.errors import FactoryError

PAGE: Final = 100
MAX_ERROR_BYTES: Final = 64_000
TIMEOUT_SECONDS: Final = 30.0
MAX_WAIT_SECONDS: Final = 20.0
MAX_TICKETS: Final = 1000
"""The most tickets read of one project at a time: the newest."""
MAX_COMMENTS: Final = 1000
"""The most comments read of one ticket: the newest."""
CARD_FIELDS: Final = "summary,status,assignee,priority,issuetype,labels,updated"


class JiraError(FactoryError):
    """A request to Jira failed. The message says what to check."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True, slots=True)
class JiraAccess:
    site: str
    email: str
    token: str = ""

    def __repr__(self) -> str:  # the token must never reach a log
        return f"JiraAccess(site={self.site!r}, email={self.email!r})"


@dataclass(frozen=True, slots=True)
class BoardInfo:
    id: int
    name: str
    type: str
    project: str


@dataclass(frozen=True, slots=True)
class Card:
    key: str
    title: str
    url: str
    status: str | None
    type: str | None
    priority: str | None
    assignee: str | None
    labels: tuple[str, ...]
    updated_at: str | None


@dataclass(frozen=True, slots=True)
class Column:
    name: str
    cards: tuple[Card, ...]


@dataclass(frozen=True, slots=True)
class BoardView:
    """One board as Jira draws it: its columns left to right, each with its cards."""

    id: int
    name: str
    type: str
    columns: tuple[Column, ...]
    shown: int
    total: int
    hidden: int
    """Cards whose status is on no column: Jira leaves them off the board too."""
    truncated: bool


@dataclass(frozen=True, slots=True)
class JiraTicket:
    """An open ticket. Its text is written by anyone who can open one: it is data."""

    key: str
    title: str
    text: str
    url: str
    reporter: str
    """The reporter's account id. Empty when Jira gives none."""
    reporter_name: str
    labels: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class JiraComment:
    """A comment on a ticket. Anyone who can comment can write one: it is data."""

    id: int
    author: str
    """The account id of who wrote it. Empty when Jira gives none."""
    author_name: str
    body: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class JiraStatus:
    name: str
    done: bool
    """True when it is in Jira's Done category, whatever its name."""


@dataclass(frozen=True, slots=True)
class JiraTransition:
    """A move the ticket's workflow allows the account from the status the ticket is in."""

    id: str
    to: str
    """The name of the status it leads to."""


class JiraTickets(Protocol):
    """What the scheduler reads and writes tickets with."""

    def tickets(
        self, project: str | None, label: str, *, open_sprint: bool = False, statuses: Sequence[str] = ()
    ) -> list[JiraTicket]:
        """The tickets that have the label and are not done, oldest first: of one Jira project, or, for None, of every
        one the account sees."""
        ...

    def comments(self, key: str) -> list[JiraComment]:
        """The ticket's comments, in the order they were written."""
        ...

    def comment(self, key: str, markdown: str) -> int:
        """Write a comment, and return Jira's id for it."""
        ...

    def labels(self, key: str) -> list[str]: ...

    def status(self, key: str) -> JiraStatus: ...

    def transitions(self, key: str) -> list[JiraTransition]:
        """The moves the ticket can make now. None when the account may not move it."""
        ...

    def move(self, key: str, transition: str) -> None:
        """Make the transition with that id."""
        ...

    def change_labels(self, key: str, add: Sequence[str], remove: Sequence[str]) -> None:
        """Add and take off labels in one edit, so the ticket's watchers are told once."""
        ...


class JiraBoards(Protocol):
    """What the dashboard's Jira block reads. Tests pass a fake."""

    @property
    def site(self) -> str:
        """The site's address, for links to its boards."""
        ...

    def me(self) -> str | None:
        """The display name of the account, for the people tab."""
        ...

    def boards(self, limit: int = 500) -> list[BoardInfo]: ...

    def board(self, board_id: int, days: int = 14, limit: int = 300) -> BoardView: ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class _HttpJira:
    """One Jira site over ``urllib``, as one account."""

    def __init__(
        self, access: JiraAccess, *, timeout: float = TIMEOUT_SECONDS, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        self._site = access.site.rstrip("/")
        basic: str = base64.b64encode(f"{access.email}:{access.token}".encode()).decode()
        self._headers = {"Authorization": f"Basic {basic}", "Accept": "application/json"}
        self._timeout = timeout
        self._sleep = sleep
        handlers: list[Any] = [_NoRedirect()]
        if urllib.parse.urlsplit(self._site).hostname in ("127.0.0.1", "localhost"):
            handlers.append(urllib.request.ProxyHandler({}))  # a server on this machine is never behind a proxy
        self._opener = urllib.request.build_opener(*handlers)

    @property
    def site(self) -> str:
        return self._site

    def _pages(self, path: str, key: str, limit: int, **params: str) -> tuple[list[Any], int | None]:
        """Items of a paged list, ``PAGE`` at a time until ``limit`` are in hand, and the ``total`` Jira gave."""
        out: list[Any] = []
        whole: int | None = None
        while len(out) < limit:
            found: Any = self._get(path, startAt=str(len(out)), maxResults=str(PAGE), **params)
            page: Any = found.get(key) if isinstance(found, dict) else None
            total: Any = found.get("total") if isinstance(found, dict) else None
            if isinstance(total, int) and not isinstance(total, bool):
                whole = total
            if not isinstance(page, list) or not page:
                break
            out += page
            if (isinstance(found, dict) and found.get("isLast") is True) or (
                isinstance(total, int) and len(out) >= total
            ):
                break
        return out, whole

    def _get(self, path: str, **params: str) -> Any:
        return self._send("GET", path, params)

    def _send(self, method: str, path: str, params: Mapping[str, str], body: Any = None) -> Any:
        query: str = urllib.parse.urlencode(params)
        url: str = f"{self._site}{urllib.parse.quote(path)}" + (f"?{query}" if query else "")
        data: bytes | None = None if body is None else json.dumps(body).encode()
        headers: dict[str, str] = self._headers | ({"Content-Type": "application/json"} if data else {})
        for attempt in (1, 2):
            request = urllib.request.Request(url, data, headers, method=method)  # noqa: S310 - the configured site
            try:
                with self._opener.open(request, timeout=self._timeout) as response:
                    answer: bytes = response.read()
                    return json.loads(answer) if answer.strip() else None
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt == 1:
                    try:
                        wait: float = float(e.headers.get("Retry-After") or 2)
                    except ValueError:
                        wait = 2.0
                    self._sleep(min(max(wait, 0.0), MAX_WAIT_SECONDS))
                    continue
                reasons: str = _reasons(e) if e.code == 400 else ""
                message: str = self._explain(e.code, path) + (f": {reasons}" if reasons else "")
                raise JiraError(message, e.code) from None
            except (urllib.error.URLError, OSError) as e:
                raise JiraError(f"could not reach Jira at {self._site}: {getattr(e, 'reason', e)}") from None
            except ValueError:
                raise JiraError(
                    f"Jira did not answer {path} with JSON: check the site URL of the jira_default connection"
                ) from None
        raise JiraError(f"Jira is limiting requests ({path}): try again in a moment", 429)

    def _explain(self, status: int, path: str) -> str:
        if status == 401:
            return "Jira refused the account: check the email and API token of the jira_default connection"
        if status == 403:
            return f"Jira does not let the account of the jira_default connection do this: {path} (403)"
        if 300 <= status < 400:
            return f"Jira redirected {path}: check the site URL of the jira_default connection"
        if status == 404:
            return f"Jira has no {path} (404): it may not exist, or the account may not see it"
        return f"Jira answered {status} to {path}"


class HttpJiraBoards(_HttpJira):
    """``JiraBoards`` over ``urllib``."""

    def me(self) -> str | None:
        found: Any = self._get("/rest/api/3/myself")
        name: Any = found.get("displayName") if isinstance(found, dict) else None
        return name if isinstance(name, str) and name else None

    def boards(self, limit: int = 500) -> list[BoardInfo]:
        """Every board the account may see, up to ``limit``."""
        found: list[BoardInfo] = []
        for row in self._pages("/rest/agile/1.0/board", "values", limit)[0][:limit]:
            ident: Any = row.get("id") if isinstance(row, dict) else None
            if not isinstance(ident, int) or isinstance(ident, bool):
                continue
            location: Any = row.get("location")
            project: Any = location.get("projectKey") if isinstance(location, dict) else ""
            found.append(
                BoardInfo(
                    ident, str(row.get("name") or f"Board {ident}"), str(row.get("type") or ""), str(project or "")
                )
            )
        return found

    def board(self, board_id: int, days: int = 14, limit: int = 300) -> BoardView:
        """A kanban board leaves out Done cards untouched for ``days``; a scrum board shows its open sprints."""
        info: Any = self._get(f"/rest/agile/1.0/board/{board_id}")
        about: dict[str, Any] = info if isinstance(info, dict) else {}
        kind: str = str(about.get("type") or "kanban")
        layout: Any = self._get(f"/rest/agile/1.0/board/{board_id}/configuration")
        raw: Any = ((layout if isinstance(layout, dict) else {}).get("columnConfig") or {}).get("columns")
        names: list[str] = []
        column_of: dict[str, int] = {}
        for index, column in enumerate(raw if isinstance(raw, list) else []):
            names.append(str(column.get("name") or ""))
            for status in column.get("statuses") or []:
                column_of.setdefault(str(status.get("id")), index)
        # One clause, in parentheses, so it reads the same however Jira joins it to the board's own filter.
        jql: str = "sprint in openSprints()" if kind == "scrum" else f"(statusCategory != Done OR updated >= -{days}d)"
        rows, whole = self._pages(
            f"/rest/agile/1.0/board/{board_id}/issue", "issues", limit, jql=jql, fields=CARD_FIELDS
        )
        read: list[Any] = rows[:limit]
        cards: list[list[Card]] = [[] for _ in names]
        hidden: int = 0
        for row in read:
            fields: dict[str, Any] = row.get("fields") or {}
            status: Any = fields.get("status")
            where: int | None = column_of.get(str(status.get("id"))) if isinstance(status, dict) else None
            if where is None:
                hidden += 1
                continue
            cards[where].append(self._card(row["key"], fields))
        total: int = whole if whole is not None else len(rows)
        return BoardView(
            id=board_id,
            name=str(about.get("name") or f"Board {board_id}"),
            type=kind,
            columns=tuple(Column(name, tuple(found)) for name, found in zip(names, cards, strict=True)),
            shown=len(read) - hidden,
            total=total,
            hidden=hidden,
            truncated=total > len(read),
        )

    def _card(self, key: str, fields: dict[str, Any]) -> Card:
        def name(value: Any, field: str = "name") -> str | None:
            found: Any = value.get(field) if isinstance(value, dict) else None
            return str(found) if found else None

        return Card(
            key=key,
            title=str(fields.get("summary") or ""),
            url=f"{self._site}/browse/{key}",
            status=name(fields.get("status")),
            type=name(fields.get("issuetype")),
            priority=name(fields.get("priority")),
            assignee=name(fields.get("assignee"), "displayName"),
            labels=tuple(str(label) for label in fields.get("labels") or []),
            updated_at=fields.get("updated"),
        )


class HttpJiraTickets(_HttpJira):
    """``JiraTickets`` over ``urllib``."""

    def tickets(
        self, project: str | None, label: str, *, open_sprint: bool = False, statuses: Sequence[str] = ()
    ) -> list[JiraTicket]:
        clauses: list[str] = [] if project is None else [f"project = {_quoted(project)}"]
        clauses += [f"labels = {_quoted(label)}", "statusCategory != Done"]
        if open_sprint:
            clauses.append("sprint in openSprints()")
        if statuses:
            clauses.append(f"status in ({', '.join(_quoted(status) for status in statuses)})")
        # Newest first, so that past MAX_TICKETS it is the old ones, which have their jobs, that are not read.
        params: dict[str, str] = {
            "jql": f"{' AND '.join(clauses)} ORDER BY created DESC",
            "fields": "summary,description,reporter,labels",
            "maxResults": str(PAGE),
        }
        found: list[JiraTicket] = []
        while len(found) < MAX_TICKETS:
            page: Any = self._get("/rest/api/3/search/jql", **params)
            about: dict[str, Any] = page if isinstance(page, dict) else {}
            found += [self._ticket(row) for row in about.get("issues") or []]
            token: Any = about.get("nextPageToken")
            if not token or token == params.get("nextPageToken"):
                break
            params["nextPageToken"] = str(token)
        return found[::-1]

    def comments(self, key: str) -> list[JiraComment]:
        # Newest first, so that past MAX_COMMENTS it is the old ones that are not read.
        rows, _ = self._pages(f"/rest/api/3/issue/{key}/comment", "comments", MAX_COMMENTS, orderBy="-created")
        return [_comment(row) for row in reversed(rows)]

    def comment(self, key: str, markdown: str) -> int:
        body: dict[str, Any] = {"body": from_markdown(markdown)}
        return int(self._send("POST", f"/rest/api/3/issue/{key}/comment", {}, body)["id"])

    def labels(self, key: str) -> list[str]:
        found: Any = self._get(f"/rest/api/3/issue/{key}", fields="labels")
        return [str(label) for label in found["fields"].get("labels") or []]

    def status(self, key: str) -> JiraStatus:
        status: dict[str, Any] = self._get(f"/rest/api/3/issue/{key}", fields="status")["fields"]["status"]
        return JiraStatus(str(status["name"]), status["statusCategory"]["key"] == "done")

    def transitions(self, key: str) -> list[JiraTransition]:
        found: Any = self._get(f"/rest/api/3/issue/{key}/transitions")
        return [JiraTransition(str(row["id"]), str(row["to"]["name"])) for row in found.get("transitions") or []]

    def move(self, key: str, transition: str) -> None:
        self._send("POST", f"/rest/api/3/issue/{key}/transitions", {}, {"transition": {"id": transition}})

    def change_labels(self, key: str, add: Sequence[str], remove: Sequence[str]) -> None:
        changes: list[dict[str, str]] = [{"add": label} for label in add] + [{"remove": label} for label in remove]
        self._send("PUT", f"/rest/api/3/issue/{key}", {}, {"update": {"labels": changes}})

    def _ticket(self, row: dict[str, Any]) -> JiraTicket:
        fields: dict[str, Any] = row.get("fields") or {}
        reporter: dict[str, Any] = fields.get("reporter") or {}
        key: str = str(row["key"])
        return JiraTicket(
            key=key,
            title=str(fields.get("summary") or ""),
            text=to_text(fields.get("description")),
            url=f"{self._site}/browse/{key}",
            reporter=str(reporter.get("accountId") or ""),
            reporter_name=str(reporter.get("displayName") or ""),
            labels=tuple(str(label) for label in fields.get("labels") or []),
        )


def _comment(row: dict[str, Any]) -> JiraComment:
    author: dict[str, Any] = row.get("author") or {}
    return JiraComment(
        id=int(row["id"]),
        author=str(author.get("accountId") or ""),
        author_name=str(author.get("displayName") or ""),
        body=to_text(row.get("body")),
        created_at=datetime.fromisoformat(row["created"]),
    )


def _quoted(value: str) -> str:
    """``value`` as a JQL string, which it cannot close."""
    escaped: str = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _reasons(error: urllib.error.HTTPError) -> str:
    """What Jira says is wrong with a request it answered 400, such as a project or a status it does not have."""
    try:
        found: Any = json.loads(error.read(MAX_ERROR_BYTES))
    except (OSError, ValueError):
        return ""
    general, by_field = (found.get("errorMessages"), found.get("errors")) if isinstance(found, dict) else (None, None)
    reasons: list[Any] = [*(general if isinstance(general, list) else [])]
    reasons += by_field.values() if isinstance(by_field, dict) else []
    return " ".join(str(reason) for reason in reasons)[:300]
