"""The platform API: the dashboard's routes, /api/v1 and the host check."""

import pytest
from dependency_injector import providers
from fastapi.testclient import TestClient

from mfactory_api import Container, build_app
from mfactory_core import DashboardSource, Planner, Projects, Queue


class FakeSource:
    def projects(self) -> Projects:
        return Projects(projects=[{"id": "demo", "jobs": []}])

    def queue(self) -> Queue:
        return Queue(rows=[{"project": "demo", "job": "001"}])

    def planner(self) -> Planner:
        return Planner(findings=[{"id": "P1"}])


def make_client(host: str = "127.0.0.1", source: DashboardSource | None = None, version: str = "1.2.3") -> TestClient:
    container = Container(env={})
    container.version.override(providers.Object(version))
    if source is not None:
        container.source.override(providers.Object(source))
    return TestClient(container.app(), base_url=f"http://{host}")


@pytest.fixture
def client() -> TestClient:
    return make_client()


def test_projects_is_an_empty_workspace_by_default(client: TestClient) -> None:
    res = client.get("/projects.json")
    assert res.status_code == 200
    assert res.json() == {"projects": [], "plan_usage": None}
    assert res.headers["cache-control"] == "no-store"


def test_queue_is_empty_by_default(client: TestClient) -> None:
    assert client.get("/queue.json").json() == {"rows": [], "errors": []}


def test_planner_has_no_findings_by_default(client: TestClient) -> None:
    body = client.get("/planner.json").json()
    assert body["findings"] == []
    assert body["counts"] == {"open": 0}
    assert body["scanned_at"] is None


def test_routes_serve_whatever_the_source_gives() -> None:
    client = make_client("localhost", source=FakeSource())
    assert client.get("/projects.json").json()["projects"] == [{"id": "demo", "jobs": []}]
    assert client.get("/queue.json").json()["rows"] == [{"project": "demo", "job": "001"}]
    assert client.get("/planner.json").json()["findings"] == [{"id": "P1"}]


def test_health(client: TestClient) -> None:
    assert client.get("/api/v1/health").json() == {"status": "ok", "version": "1.2.3"}


def test_another_host_is_refused() -> None:
    client = make_client("evil.example")
    assert client.get("/projects.json").status_code == 400


def test_the_composition_root_builds_a_working_app() -> None:
    client = TestClient(build_app({}), base_url="http://127.0.0.1")
    assert client.get("/projects.json").json() == {"projects": [], "plan_usage": None}
    assert client.get("/api/v1/health").json()["status"] == "ok"
