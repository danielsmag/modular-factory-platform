"""The platform API: the dashboard's routes, /api/v1 and the host check."""

from pathlib import Path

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
    assert res.json() == {"projects": [], "plan_usage": None, "problems": []}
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
    assert client.get("/projects.json").json() == {"projects": [], "plan_usage": None, "problems": []}
    assert client.get("/api/v1/health").json()["status"] == "ok"


# ---- MFACTORY_API_REPO: one project, read from its files ---------------------


def repo_client(repo: Path) -> TestClient:
    return TestClient(build_app({"MFACTORY_API_REPO": str(repo)}), base_url="http://127.0.0.1")


def test_with_a_repo_the_workspace_is_that_project_and_its_pipes(tmp_path: Path) -> None:
    pipes: Path = tmp_path / "factory" / "pipes"
    pipes.mkdir(parents=True)
    (pipes / "hotfix.yaml").write_text("pipes:\n  hotfix:\n    extends: default\n")
    (pipes / "broken.yaml").write_text(
        "pipes:\n  broken:\n    extends: default\n    steps:\n      spec: { on: { DONE: biuld } }\n"
    )

    body = repo_client(tmp_path).get("/projects.json").json()
    [project] = body["projects"]
    assert (project["id"], project["path"], project["error"], project["jobs"]) == (
        tmp_path.name,
        str(tmp_path),
        None,
        [],
    )
    assert [p["name"] for p in project["pipelines"]["pipelines"]] == ["default", "hotfix"]
    assert project["pipelines"]["default"] == "default"
    [problem] = project["pipelines"]["problems"]
    assert problem.startswith(
        'factory/pipes/broken.yaml: pipe "broken" step "spec": the DONE edge points at unknown step'
    )
    assert project["graph"]["start"] == "intake"
    assert {"key": "pipes.folder", "value": "factory/pipes", "source": "default"} in project["config"]


def test_a_bad_setting_is_shown_on_the_project_and_the_pipes_still_load(tmp_path: Path) -> None:
    (tmp_path / "factory").mkdir()
    (tmp_path / "factory" / "factory.toml").write_text("[pipes]\nfolder = 3\n")

    [project] = repo_client(tmp_path).get("/projects.json").json()["projects"]
    assert "factory/factory.toml" in project["error"] and "default settings" in project["error"]
    assert project["config"] is None
    assert [p["name"] for p in project["pipelines"]["pipelines"]] == ["default"]
