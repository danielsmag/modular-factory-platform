"""The platform API: the dashboard's routes, /api/v1 and the host check."""

from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from dependency_injector import providers
from fastapi.testclient import TestClient

from mfactory_agents.evals import CaseResult, Check, EvalReport
from mfactory_agents.records import report_to_dict
from mfactory_agents.store import AgentStoreState, Deployment, EvalRun, EvalRunSummary
from mfactory_api import Container, build_app
from mfactory_core import DashboardSource, Planner, Projects, Queue


class FakeSource:
    def projects(self) -> Projects:
        return Projects(projects=[{"id": "demo", "jobs": []}])

    def queue(self) -> Queue:
        return Queue(rows=[{"project": "demo", "job": "001"}])

    def planner(self) -> Planner:
        return Planner(findings=[{"id": "P1"}])

    def file(self, project: str, path: str) -> bytes | None:
        return None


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


def test_the_factory_folder_is_listed_and_its_files_served_as_text(tmp_path: Path) -> None:
    factory: Path = tmp_path / "factory"
    (factory / "pipes").mkdir(parents=True)
    (factory / "pipes" / "hotfix.yaml").write_text("pipes:\n  hotfix:\n    extends: default\n")
    (factory / "factory.local.toml").write_text("token = 'secret'\n")
    (tmp_path / "README.md").write_text("outside factory/\n")
    client = repo_client(tmp_path)

    [project] = client.get("/projects.json").json()["projects"]
    assert project["files"] == [{"path": "factory/pipes/hotfix.yaml", "size": 38}]
    res = client.get(f"/projects/{tmp_path.name}/files/factory/pipes/hotfix.yaml")
    assert res.text.startswith("pipes:\n  hotfix:")
    assert res.headers["content-type"] == "text/plain; charset=utf-8"
    for hidden in ("factory/factory.local.toml", "README.md", "factory/../README.md"):
        assert client.get(f"/projects/{tmp_path.name}/files/{hidden}").status_code == 404
    assert client.get("/projects/other/files/factory/pipes/hotfix.yaml").status_code == 404


def test_a_bad_setting_is_shown_on_the_project_and_the_pipes_still_load(tmp_path: Path) -> None:
    (tmp_path / "factory").mkdir()
    (tmp_path / "factory" / "factory.toml").write_text("[pipes]\nfolder = 3\n")

    [project] = repo_client(tmp_path).get("/projects.json").json()["projects"]
    assert "factory/factory.toml" in project["error"] and "default settings" in project["error"]
    assert project["config"] is None
    assert [p["name"] for p in project["pipelines"]["pipelines"]] == ["default"]


# ---- /api/v1/connections ---------------------------------------------------


def test_connections_can_be_managed_and_secrets_never_come_back() -> None:
    from typing import Self

    from mfactory_api.routes.connections import ConnectionsState
    from mfactory_connections import Connection, Connections, ConnectionStore, StoreContext

    class Memory(ConnectionStore):  # no `kind`, so it is not registered
        label = "Memory"

        def __init__(self) -> None:
            self.records: dict[str, dict[str, Any]] = {}

        @classmethod
        def from_context(cls, context: StoreContext) -> Self:
            return cls()

        def get(self, conn_id: str) -> Connection | None:
            r = self.records.get(conn_id)
            return None if r is None else Connection.from_record(conn_id, r)

        def list(self) -> list[Connection]:
            return [Connection.from_record(k, r) for k, r in sorted(self.records.items())]

        def save(self, connection: Connection) -> None:
            self.records[connection.conn_id] = connection.to_record()

        def delete(self, conn_id: str) -> bool:
            return self.records.pop(conn_id, None) is not None

    memory = Memory()
    container = Container(env={})
    container.connections.override(providers.Object(ConnectionsState(Connections({"memory": memory}, "memory"))))
    client = TestClient(container.app(), base_url="http://127.0.0.1")
    write = {"X-Requested-By": "mfactory"}
    new = {
        "conn_id": "jira_main",
        "conn_type": "jira",
        "values": {"url": "https://a.atlassian.net", "email": "a@b.c", "token": "s3cret"},
    }

    assert client.post("/api/v1/connections", json=new).status_code == 403  # no header: another site's form
    created = client.post("/api/v1/connections", json=new, headers=write)
    assert created.status_code == 201 and created.json()["values"]["token"] == "***"
    assert client.post("/api/v1/connections", json=new, headers=write).status_code == 409

    edited = client.put(
        "/api/v1/connections/jira_main", json={"values": {"token": "***", "email": "c@d.e"}}, headers=write
    )
    assert edited.status_code == 200
    assert memory.records["jira_main"]["values"] == {
        "url": "https://a.atlassian.net",
        "email": "c@d.e",
        "token": "s3cret",
    }

    listing = client.get("/api/v1/connections").json()
    assert listing["configured"] and listing["default"] == "memory"
    assert listing["connections"] == [
        {
            "conn_id": "jira_main",
            "conn_type": "jira",
            "description": "",
            "store": "memory",
            "values": {"url": "https://a.atlassian.net", "email": "c@d.e", "token": "***"},
        }
    ]
    assert "s3cret" not in client.get("/api/v1/connections").text
    assert {t["conn_type"] for t in listing["types"]} == {"anthropic", "github", "http", "jira", "slack"}

    assert client.delete("/api/v1/connections/jira_main", headers=write).status_code == 204
    assert client.delete("/api/v1/connections/jira_main", headers=write).status_code == 404

    unset = TestClient(build_app({}), base_url="http://127.0.0.1").get("/api/v1/connections").json()
    assert (unset["configured"], unset["error"]) == (False, "Connections live in a home repository: set MFACTORY_HOME")


# ---- /api/v1/agents --------------------------------------------------------


class MemoryAgentStore:
    """An AgentStore in memory, in the order the real one answers."""

    def __init__(self) -> None:
        self.run_rows: list[tuple[EvalRunSummary, tuple[CaseResult, ...]]] = []
        self.rows: list[Deployment] = []

    def save_run(self, report: EvalReport, source: str) -> EvalRunSummary:
        summary = EvalRunSummary(
            len(self.run_rows) + 1,
            report.agent,
            report.content_hash,
            report.model,
            report.passed,
            report.total,
            report.pass_rate,
            report.required_rate,
            source,
            report.started_at,
            report.seconds,
        )
        self.run_rows.append((summary, report.results))
        return summary

    def runs(self, agent: str | None = None, limit: int = 100) -> list[EvalRunSummary]:
        return [s for s, _ in reversed(self.run_rows) if agent in (None, s.agent)][:limit]

    def latest_runs(self) -> dict[str, EvalRunSummary]:
        return {s.agent: s for s, _ in self.run_rows}

    def run(self, run_id: int) -> EvalRun | None:
        return next((EvalRun(s, cases) for s, cases in self.run_rows if s.id == run_id), None)

    def deploy(
        self, name: str, content_hash: str, spec: Mapping[str, Any], files: Mapping[str, str], eval_run_id: int | None
    ) -> Deployment:
        version: int = 1 + sum(1 for d in self.rows if d.name == name)
        row = Deployment(len(self.rows) + 1, name, version, content_hash, spec, files, eval_run_id, datetime.now(UTC))
        self.rows.append(row)
        return row

    def deployments(self, name: str) -> list[Deployment]:
        return [d for d in reversed(self.rows) if d.name == name]

    def latest_deployments(self) -> dict[str, Deployment]:
        return {d.name: d for d in self.rows}


def test_agents_are_deployed_from_the_home_and_an_edit_marks_them_changed(tmp_path: Path) -> None:
    (tmp_path / "platform.toml").write_text("schema = 1\n")
    reviewer: Path = tmp_path / "agents" / "reviewer"
    (reviewer / "evals").mkdir(parents=True)
    (reviewer / "agent.yaml").write_text("extends: reviewer\nextra_prompt: extra.md\n")
    (reviewer / "extra.md").write_text("Billing service: money is high risk.")
    triage: Path = tmp_path / "agents" / "ticket-triage"
    triage.mkdir()
    (triage / "agent.yaml").write_text("model: anthropic:claude-opus-5-5\nprompt: prompt.md\n")
    (triage / "prompt.md").write_text("Sort the ticket.")

    container = Container(env={"MFACTORY_HOME": str(tmp_path)})
    store = MemoryAgentStore()
    container.agent_store.override(providers.Object(AgentStoreState(store)))
    client = TestClient(container.app(), base_url="http://127.0.0.1")
    write = {"X-Requested-By": "mfactory"}

    def status_of_reviewer() -> dict[str, Any]:
        return {a["name"]: a for a in client.get("/api/v1/agents").json()["agents"]}["reviewer"]

    listing = client.get("/api/v1/agents").json()
    assert {a["name"]: a["status"] for a in listing["agents"]} == {
        "intake": "live",  # a default is always live
        "reviewer": "not-deployed",
        "ticket-triage": "not-deployed",
    }
    assert client.post("/api/v1/agents/reviewer/deploy", json={}).status_code == 403  # no header

    first = client.post("/api/v1/agents/reviewer/deploy", json={}, headers=write)
    assert first.status_code == 201 and first.json()["deployment"]["version"] == 1
    assert store.rows[0].files == {
        "agent.yaml": "extends: reviewer\nextra_prompt: extra.md\n",
        "extra.md": "Billing service: money is high risk.",
    }
    again = client.post("/api/v1/agents/reviewer/deploy", headers=write)  # no body at all
    assert again.status_code == 200 and again.json()["changed"] is False and len(store.rows) == 1
    assert status_of_reviewer()["status"] == "live"

    (reviewer / "extra.md").write_text("Billing service: money is high risk. Check rounding.")
    assert status_of_reviewer()["status"] == "changed"  # the draft moved on; the deployment did not

    # An eval run may vouch only for the draft it ran: this one ran the draft before the edit above.
    stale = EvalReport("reviewer", first.json()["deployment"]["content_hash"], "m", (), 1.0, datetime.now(UTC), 1.0)
    run_id: int = client.post("/api/v1/evals", json=report_to_dict(stale), headers=write).json()["id"]
    refused = client.post("/api/v1/agents/reviewer/deploy", json={"eval_run": run_id}, headers=write)
    assert refused.status_code == 409 and "Run the evals again" in refused.json()["detail"]["message"]

    case = CaseResult("a", (Check("outcome", True, "ok"),), "answer", "PASS", (), 0.1)
    now = EvalReport("reviewer", status_of_reviewer()["content_hash"], "m", (case,), 1.0, datetime.now(UTC), 1.0)
    run_id = client.post("/api/v1/evals", json=report_to_dict(now), headers=write).json()["id"]
    second = client.post("/api/v1/agents/reviewer/deploy", json={"eval_run": run_id}, headers=write)
    assert second.status_code == 201 and second.json()["deployment"]["version"] == 2
    detail = client.get("/api/v1/agents/reviewer").json()
    assert [d["version"] for d in detail["deployments"]] == [2, 1]
    assert detail["deployments"][0]["eval"]["ok"] is True and detail["status"] == "live"
    assert sorted(detail["files"]) == ["agent.yaml", "extra.md"]
    assert detail["extra_prompt"].endswith("Check rounding.")
    assert client.get(f"/api/v1/evals/{run_id}").json()["cases"][0]["checks"][0]["kind"] == "outcome"

    (triage / "agent.yaml").write_text("model: anthropic:claude-opus-5-5\nprompt: missing.md\n")
    broken = client.post("/api/v1/agents/ticket-triage/deploy", json={}, headers=write)
    assert broken.status_code == 409 and "not a file" in broken.json()["detail"]["problems"][0]
    assert client.get("/api/v1/agents").json()["problems"][0]["agent"] == "ticket-triage"
    assert client.post("/api/v1/agents/intake/deploy", json={}, headers=write).status_code == 409  # a default
    assert client.post("/api/v1/agents/nope/deploy", json={}, headers=write).status_code == 404

    unset = TestClient(build_app({}), base_url="http://127.0.0.1")
    assert unset.get("/api/v1/agents").json()["store_error"].startswith("deployments and eval runs need")
    assert unset.post("/api/v1/agents/reviewer/deploy", json={}, headers=write).status_code == 503
