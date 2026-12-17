"""The Board's tracker routes: GitHub issues and Jira boards, answered from fakes through the API."""

from datetime import UTC, datetime

from dependency_injector import providers
from fastapi.testclient import TestClient

from mfactory_api import Container
from mfactory_core.dashboard import ProjectNotFoundError
from mfactory_core.github import Comment, GitHubError, IssueDetail, OpenIssue
from mfactory_core.jira import BoardInfo, BoardView, Card, Column, JiraBoards
from mfactory_core.trackers import TrackerFeeds


class FakeGitHub:
    def __init__(self) -> None:
        self.broken = False

    def open_issues(self, repo: str, limit: int) -> list[OpenIssue]:
        if self.broken:
            raise GitHubError(f"{repo}: GitHub refused the token (401)")
        return [OpenIssue(7, "Fix it", f"https://github.com/{repo}/issues/7", "ana", ("bo",), ("bug",), "t1", "t2")]

    def issue(self, repo: str, number: int) -> IssueDetail:
        if number != 7:
            raise GitHubError(f"{repo}: GitHub has no such issue (404)", 404)
        comment = Comment(1, "bo", "On it", datetime(2026, 12, 16, 9, 0, tzinfo=UTC))
        return IssueDetail(
            7, "Fix it", f"https://github.com/{repo}/issues/7", "ana", ("bug",), "t1", "t2", "It breaks", (comment,)
        )

    def viewer(self, repo: str) -> str | None:
        return "bo"


class FakeJira:
    site = "https://acme.atlassian.net"

    def me(self) -> str | None:
        return "Bo B"

    def boards(self, limit: int = 500) -> list[BoardInfo]:
        return [BoardInfo(3, "Team", "kanban", "ACME")]

    def board(self, board_id: int, days: int = 14, limit: int = 300) -> BoardView:
        card = Card("ACME-1", "Do it", f"{self.site}/browse/ACME-1", "To Do", "Task", "High", "Bo B", ("x",), "t")
        return BoardView(board_id, "Team", "kanban", (Column("To Do", (card,)),), 1, 1, 0, False)


def repo_of(project: str) -> str:
    if project != "shop":
        raise ProjectNotFoundError(f'no project is named "{project}". Projects: shop')
    return "acme/shop"


def make_client(github: FakeGitHub, jira: JiraBoards | None) -> TestClient:
    container = Container(env={})
    container.trackers.override(providers.Object(TrackerFeeds(repo_of, github, lambda: jira)))
    return TestClient(container.app(), base_url="http://127.0.0.1")


def test_the_board_reads_issues_and_boards_and_shows_failures_in_its_own_block() -> None:
    github = FakeGitHub()
    client = make_client(github, FakeJira())

    issues = client.get("/projects/shop/github/issues").json()
    assert issues["me"] == "bo"
    assert issues["issues"][0] | {"updated_at": 0} == {
        "number": 7, "title": "Fix it", "url": "https://github.com/acme/shop/issues/7", "author": "ana",
        "assignees": ["bo"], "labels": ["bug"], "created_at": "t1", "updated_at": 0,
    }  # fmt: skip

    issue = client.get("/projects/shop/issues/7").json()
    assert issue["body"] == "It breaks"
    assert issue["comment_count"] == 1
    assert issue["comments"][0] == {"author": "bo", "created_at": "2026-12-16T09:00:00+00:00", "body": "On it"}
    assert client.get("/projects/shop/issues/8").status_code == 502
    assert client.get("/projects/nope/issues/7").status_code == 404

    boards = client.get("/projects/shop/jira/boards").json()
    assert boards["me"] == "Bo B"
    assert boards["boards"][0]["url"] == "https://acme.atlassian.net/secure/RapidBoard.jspa?rapidView=3"
    board = client.get("/projects/shop/jira/boards/3").json()
    assert board["columns"][0]["cards"][0]["key"] == "ACME-1"

    assert client.get("/projects/nope/github/issues").status_code == 404
    assert client.get("/projects/shop/jira/boards/abc").status_code == 404

    # A refused token answers 502 with the message the block shows; the Jira block still loads.
    github.broken = True
    client = make_client(github, FakeJira())
    broken = client.get("/projects/shop/github/issues")
    assert broken.status_code == 502
    assert "refused the token" in broken.json()["error"]
    assert client.get("/projects/shop/jira/boards").status_code == 200


def test_without_a_jira_connection_the_block_says_so() -> None:
    body = make_client(FakeGitHub(), None).get("/projects/shop/jira/boards").json()
    assert body["boards"] == []
    assert "jira_default" in body["note"]
