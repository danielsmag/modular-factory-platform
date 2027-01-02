"""The platform API: the dashboard's routes, /api/v1 and the host check."""

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Self

import pytest
from dependency_injector import providers
from fakes import (
    MemoryActivityStore,
    MemoryAuditStore,
    MemoryBudgetStore,
    MemoryFindingStore,
    MemoryJobStore,
    MemoryPlannerStore,
    MemoryTaskStore,
    MemoryUserStore,
)
from fastapi.testclient import TestClient

from mfactory_agents.store import AgentStoreState, Deployment
from mfactory_api import Container, build_app
from mfactory_connections import Connection, Connections, ConnectionsState, ConnectionStore, StoreContext
from mfactory_core import DashboardSource, Projects, Queue
from mfactory_core.budgets import Budgets
from mfactory_core.home import init_home
from mfactory_core.jobs import IssueRef, JobStoreState, Ticket
from mfactory_core.pipes import Pipeline, PipeSet, load_pipes
from mfactory_core.planner import Findings, PlannerError, PlannerService, Scans, Schedule, Tasks
from mfactory_core.redact import Redactor
from mfactory_core.users import AuditLog, UserStoreState, hash_password
from mfactory_core.users.auth import token_digest


class FakeSource:
    def projects(self) -> Projects:
        return Projects(projects=[{"id": "demo", "jobs": []}])

    def queue(self) -> Queue:
        return Queue(rows=[{"project": "demo", "job": "001"}])

    def file(self, project: str, path: str) -> bytes | None:
        return None

    def project_teams(self) -> None:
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


def test_routes_serve_whatever_the_source_gives() -> None:
    client = make_client("localhost", source=FakeSource())
    assert client.get("/projects.json").json()["projects"] == [{"id": "demo", "jobs": []}]
    assert client.get("/queue.json").json()["rows"] == [{"project": "demo", "job": "001"}]


def test_health(client: TestClient) -> None:
    assert client.get("/api/v1/health").json() == {"status": "ok", "version": "1.2.3"}
    schema = client.get("/api/v1/openapi.json").json()
    assert set(schema["components"]["securitySchemes"]) == {"API token", "Write header"}  # the Authorize button's
    assert schema["paths"]["/api/v1/auth/me"]["get"]["security"] == [{"API token": []}]  # so the page sends it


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


class MemoryConnections(ConnectionStore):  # no `kind`, so it is not registered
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


def test_connections_can_be_managed_and_secrets_never_come_back() -> None:
    memory = MemoryConnections()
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
    types = {t["conn_type"] for t in listing["types"]}
    assert types == {"a2a", "agentcore", "anthropic", "github", "github_app", "http", "jira", "llm", "mcp", "slack"}

    assert client.delete("/api/v1/connections/jira_main", headers=write).status_code == 204
    assert client.delete("/api/v1/connections/jira_main", headers=write).status_code == 404

    unset = TestClient(build_app({}), base_url="http://127.0.0.1").get("/api/v1/connections").json()
    assert (unset["configured"], unset["error"]) == (False, "Connections live in a home repository: set MFACTORY_HOME")


# ---- /api/v1/agents --------------------------------------------------------


class MemoryAgentStore:
    """The deployments half of AgentStore, in memory: all this test uses of it. No eval run was made."""

    def __init__(self) -> None:
        self.rows: list[Deployment] = []

    def latest_runs(self) -> dict[str, Any]:
        return {}

    def deploy(
        self, name: str, content_hash: str, spec: Mapping[str, Any], files: Mapping[str, str], eval_run_id: int | None
    ) -> Deployment:
        version: int = 1 + sum(1 for d in self.rows if d.name == name)
        self.rows.append(
            Deployment(len(self.rows) + 1, name, version, content_hash, spec, files, eval_run_id, datetime.now(UTC))
        )
        return self.rows[-1]

    def deployments(self, name: str) -> list[Deployment]:
        return [d for d in reversed(self.rows) if d.name == name]

    def latest_deployments(self) -> dict[str, Deployment]:
        return {d.name: d for d in self.rows}


def test_agents_are_deployed_from_the_home_and_an_edit_marks_them_changed(tmp_path: Path) -> None:
    (tmp_path / "platform.toml").write_text("schema = 1\n")
    reviewer: Path = tmp_path / "agents" / "reviewer"
    reviewer.mkdir(parents=True)
    (reviewer / "agent.yaml").write_text("extends: reviewer\nextra_prompt: extra.md\n")
    (reviewer / "extra.md").write_text("Billing service: money is high risk.")

    container = Container(env={"MFACTORY_HOME": str(tmp_path)})
    container.agent_store.override(providers.Object(AgentStoreState(MemoryAgentStore())))
    client = TestClient(container.app(), base_url="http://127.0.0.1")
    write = {"X-Requested-By": "mfactory"}
    deploy = "/api/v1/agents/reviewer/deploy"

    def status() -> str:
        return {a["name"]: a for a in client.get("/api/v1/agents").json()["agents"]}["reviewer"]["status"]

    assert status() == "not-deployed"
    assert client.post(deploy, json={}).status_code == 403  # no header: another site's form
    first = client.post(deploy, json={}, headers=write)
    assert first.status_code == 201 and first.json()["deployment"]["version"] == 1
    assert client.post(deploy, headers=write).status_code == 200  # unchanged: nothing new is stored
    assert status() == "live"

    (reviewer / "extra.md").write_text("Billing service: money is high risk. Check rounding.")
    assert status() == "changed"  # the draft moved on; the deployment did not

    (reviewer / "agent.yaml").write_text("extends: reviewer\nextra_prompt: missing.md\n")
    broken = client.post(deploy, json={}, headers=write)
    assert broken.status_code == 409 and "not a file" in broken.json()["detail"]["problems"][0]


# ---- /api/v1/jobs ----------------------------------------------------------


def test_jobs_are_created_and_moved_through_the_api(tmp_path: Path) -> None:
    store = MemoryJobStore()
    container = Container(env={"MFACTORY_API_REPO": str(tmp_path)})
    container.job_store.override(providers.Object(JobStoreState(store)))
    client = TestClient(container.app(), base_url="http://127.0.0.1")
    write = {"X-Requested-By": "mfactory"}
    new: dict[str, Any] = {"project": tmp_path.name, "title": "Printing fails", "text": "Page 2 is blank."}

    assert client.post("/api/v1/jobs", json=new).status_code == 403  # no header: another site's form
    missing = client.post("/api/v1/jobs", json=new | {"project": "nope"}, headers=write)
    assert missing.status_code == 404 and missing.json()["detail"].startswith('no project is named "nope"')
    created = client.post("/api/v1/jobs", json=new, headers=write)
    assert created.status_code == 201
    job: dict[str, Any] = created.json()
    assert (job["id"], job["pipe"], job["step"], job["status"]) == (1, "default", "intake", "running")
    assert job["outcomes"] == ["ACCEPT", "NEEDS-INFO", "REJECT"]

    # The intake step's outcome reported by hand, with its text, which later steps read as intake.md.
    outcome = f"/api/v1/jobs/{job['id']}/outcome"
    report = {"step": "intake", "outcome": "NEEDS-INFO", "text": "Which printer?"}
    moved = client.post(outcome, json=report, headers=write).json()
    assert (moved["step"], moved["status"], moved["who"], moved["files"][0]["name"]) == (
        "ask-author",
        "waiting",
        "author",
        "intake.md",
    )
    assert client.get(f"/api/v1/jobs/{job['id']}/files/intake.md").text == "Which printer?"
    stale = client.post(outcome, json=report, headers=write)  # sent again from a page that did not reload
    assert stale.status_code == 409 and stale.json()["detail"] == "job MF-1 has moved on: it is at ask-author now"
    wrong = client.post(outcome, json={"step": "ask-author", "outcome": "ACCEPT"}, headers=write)
    assert wrong.status_code == 409 and "takes ANSWER, REJECT, MERGED" in wrong.json()["detail"]

    listed = client.get("/api/v1/jobs", params={"status": "waiting"}).json()
    assert [(j["id"], j["step"]) for j in listed["jobs"]] == [(1, "ask-author")]
    steps: list[str] = listed["pipes"][listed["jobs"][0]["pipe_digest"]]  # without debug, which is switched off
    assert steps[:2] == ["intake", "ask-author"] and "build" in steps and "debug" not in steps
    shown = client.get("/api/v1/jobs/1").json()
    assert [(e["step"], e["outcome"], e["by"]) for e in shown["history"]] == [("intake", "NEEDS-INFO", None)]
    assert TestClient(build_app({}), base_url="http://127.0.0.1").get("/api/v1/jobs").json()["error"] == (
        "jobs need the platform database: set MFACTORY_DATABASE_URL"
    )


def test_with_users_every_page_of_data_needs_a_sign_in() -> None:
    users = MemoryUserStore()
    users.create("admin", "Administrator", hash_password("s3cret"), org_admin=True)
    container = Container(env={})
    container.user_store.override(providers.Object(UserStoreState(users)))
    client = TestClient(container.app(), base_url="http://127.0.0.1", headers={"X-Requested-By": "mfactory"})

    assert client.get("/projects.json").status_code == 401
    assert client.get("/api/v1/health").status_code == 200
    assert client.post("/api/v1/auth/login", json={"username": "admin", "password": "no"}).status_code == 401
    signed_in = client.post("/api/v1/auth/login", json={"username": "Admin", "password": "s3cret"})
    assert signed_in.status_code == 200 and "Secure" not in signed_in.headers["set-cookie"]
    https = TestClient(container.app(), base_url="https://localhost", headers={"X-Requested-By": "mfactory"})
    over_https = https.post("/api/v1/auth/login", json={"username": "admin", "password": "s3cret"})
    assert "Secure" in over_https.headers["set-cookie"] and https.get("/projects.json").status_code == 200
    assert client.get("/api/v1/auth/me").json()["user"] == {
        "username": "admin",
        "name": "Administrator",
        "org_admin": True,
    }
    assert client.get("/projects.json").status_code == 200

    made = client.post("/api/v1/account/tokens", json={"name": "script"}).json()
    listed = client.get("/api/v1/account/tokens").json()["tokens"]
    assert [t["name"] for t in listed] == ["script"] and "token" not in listed[0]  # the secret is given once
    lasts = datetime.fromisoformat(made["expires_at"]) - datetime.fromisoformat(made["created_at"])
    assert round(lasts / timedelta(days=1)) == 90
    for days in (0, 366):  # a year at most, and never without an end
        refused = client.post("/api/v1/account/tokens", json={"name": "script", "expires_in_days": days})
        assert refused.status_code == 400
    assert made["token"] not in Redactor()(f"used {made['token']}")
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/projects.json").status_code == 401

    # A token signs a script in as its user, but makes no more tokens. Removed, it stops working.
    bearer = {"Authorization": f"Bearer {made['token']}"}
    assert client.get("/projects.json", headers=bearer).status_code == 200
    assert client.post("/api/v1/account/tokens", json={"name": "more"}, headers=bearer).status_code == 403
    assert client.post("/api/v1/auth/login", json={"username": "admin", "password": "s3cret"}).status_code == 200
    assert client.get("/projects.json", headers={"Authorization": "Bearer mfp_wrong"}).status_code == 401  # no fallback
    assert client.delete(f"/api/v1/account/tokens/{made['id']}").status_code == 204
    assert client.get("/projects.json", headers=bearer).status_code == 401

    # One that has run out is refused, and stays listed. One from before tokens had an end goes on working.
    users.add_token(1, "ended", token_digest("mfp_ended"), datetime.now(UTC) - timedelta(seconds=1))
    users.add_token(1, "old", token_digest("mfp_old"), None)
    used = [client.get("/projects.json", headers={"Authorization": f"Bearer mfp_{t}"}) for t in ("ended", "old")]
    assert [answer.status_code for answer in used] == [401, 200]
    assert [t["name"] for t in client.get("/api/v1/account/tokens").json()["tokens"]] == ["ended", "old"]


def test_a_team_admin_manages_their_own_team_and_no_other() -> None:
    users = MemoryUserStore()
    users.create("admin", "Administrator", hash_password("s3cret-pw"), org_admin=True)
    container = Container(env={})
    container.user_store.override(providers.Object(UserStoreState(users)))

    def signed_in(username: str, password: str) -> TestClient:
        client = TestClient(container.app(), base_url="http://127.0.0.1", headers={"X-Requested-By": "mfactory"})
        assert client.post("/api/v1/auth/login", json={"username": username, "password": password}).status_code == 200
        return client

    admin = signed_in("admin", "s3cret-pw")
    for name in ("dana", "noa"):
        assert admin.post("/api/v1/users", json={"username": name, "password": "s3cret-pw"}).status_code == 201
    for slug in ("web", "pay"):
        assert admin.post("/api/v1/teams", json={"slug": slug}).status_code == 201
    assert admin.put("/api/v1/teams/web/members/dana", json={"admin": True}).status_code == 204

    dana = signed_in("dana", "s3cret-pw")
    assert dana.put("/api/v1/teams/web/members/noa", json={}).status_code == 204
    assert dana.put("/api/v1/teams/pay/members/noa", json={}).status_code == 403
    assert dana.get("/api/v1/users").status_code == 403
    [team] = dana.get("/api/v1/teams").json()["teams"]
    assert (team["slug"], [m["username"] for m in team["members"]]) == ("web", ["dana", "noa"])
    assert dana.put("/api/v1/account", json={"accounts": {"github": "@Dana"}}).json()["accounts"] == {"github": "dana"}
    taken = signed_in("noa", "s3cret-pw").put("/api/v1/account", json={"accounts": {"github": "dana"}})
    assert taken.status_code == 409


class TeamSource(FakeSource):
    """Two projects, one of the team ``web`` and one of ``pay``, both on the pipes in ``folder``."""

    def __init__(self, folder: Path) -> None:
        self._pipes: PipeSet = load_pipes(folder)

    def projects(self) -> Projects:
        return Projects(projects=[{"id": name, "team": team} for name, team in self.project_teams().items()])

    def project_teams(self) -> dict[str, str]:
        return {"shop": "web", "bank": "pay"}

    def pipeline(self, project: str, name: str | None = None) -> Pipeline:
        return self._pipes.get(name or "default")


def test_a_user_sees_and_answers_only_their_teams_jobs(tmp_path: Path) -> None:
    users = MemoryUserStore()
    users.create("admin", "Administrator", hash_password("s3cret-pw"), org_admin=True)
    dana = users.create("dana", "Dana", hash_password("s3cret-pw"))
    web = users.create_team("web", "Web")
    assert dana is not None and web is not None
    users.create_team("pay", "Pay")
    users.set_member(web.id, dana.id, admin=False)
    container = Container(env={})
    container.user_store.override(providers.Object(UserStoreState(users)))
    container.job_store.override(providers.Object(JobStoreState(MemoryJobStore())))
    container.source.override(providers.Object(TeamSource(tmp_path)))

    def signed_in(username: str) -> TestClient:
        client = TestClient(container.app(), base_url="http://127.0.0.1", headers={"X-Requested-By": "mfactory"})
        body: dict[str, str] = {"username": username, "password": "s3cret-pw"}
        assert client.post("/api/v1/auth/login", json=body).status_code == 200
        return client

    admin, member = signed_in("admin"), signed_in("dana")
    # The shop's job comes from someone else's issue, so only they answer what it asks its author.
    issue = Ticket(IssueRef("1", "https://github.com/acme/shop/issues/1", "someone"), "Broken", "")
    assert container.jobs().create_from_issue("shop", None, issue) is not None
    assert admin.post("/api/v1/jobs", json={"project": "bank", "title": "Broken"}).status_code == 201

    assert [p["id"] for p in member.get("/projects.json").json()["projects"]] == ["shop"]
    assert [j["project"] for j in member.get("/api/v1/jobs").json()["jobs"]] == ["shop"]
    report: dict[str, str] = {"step": "intake", "outcome": "NEEDS-INFO"}
    assert member.get("/api/v1/jobs/2").status_code == 404
    assert member.post("/api/v1/jobs/2/outcome", json=report).status_code == 404
    moved = member.post("/api/v1/jobs/1/outcome", json=report).json()
    assert (moved["history"][0]["by"], moved["history"][0]["by_name"]) == ("user:dana", "Dana")
    assert moved["may_answer"] is False  # the job now waits for its author
    assert member.post("/api/v1/jobs/1/outcome", json={"step": moved["step"], "outcome": "ANSWER"}).status_code == 403
    assert member.post("/api/v1/connections", json={"conn_id": "x", "conn_type": "http"}).status_code == 403

    # The list says whose team a job is, and who approved or rejected it last.
    rejected = admin.post("/api/v1/jobs/1/outcome", json={"step": moved["step"], "outcome": "REJECT"}).json()
    listed = member.get("/api/v1/jobs").json()["jobs"][0]
    assert (listed["team"], listed["decided"]) == (
        "web",
        {"outcome": "REJECT", "step": moved["step"], "by": "user:admin", "by_name": "Administrator"},
    )
    assert rejected["status"] == "rejected"


def test_an_admin_caps_what_a_project_spends_and_a_member_sees_only_theirs() -> None:
    users = MemoryUserStore()
    users.create("admin", "Administrator", hash_password("s3cret-pw"), org_admin=True)
    dana, web = users.create("dana", "Dana", hash_password("s3cret-pw")), users.create_team("web", "Web")
    assert dana is not None and web is not None
    users.set_member(web.id, dana.id, admin=True)
    container = Container(env={})
    container.user_store.override(providers.Object(UserStoreState(users)))
    source = TeamSource(Path())
    container.source.override(providers.Object(source))
    container.budgets.override(
        providers.Object(Budgets(MemoryBudgetStore(shop="12.5", bank="30"), source.project_teams))
    )

    def signed_in(username: str) -> TestClient:
        client = TestClient(container.app(), base_url="http://127.0.0.1", headers={"X-Requested-By": "mfactory"})
        body: dict[str, str] = {"username": username, "password": "s3cret-pw"}
        assert client.post("/api/v1/auth/login", json=body).status_code == 200
        return client

    admin, member = signed_in("admin"), signed_in("dana")
    assert admin.put("/api/v1/budgets/projects/shop", json={"monthly_usd": 12.5}).status_code == 204
    assert admin.put("/api/v1/budgets/organization", json={"monthly_usd": 100}).status_code == 204
    assert admin.put("/api/v1/budgets/projects/shop", json={"monthly_usd": -1}).status_code == 400
    assert admin.put("/api/v1/budgets/projects/none", json={"monthly_usd": 1}).status_code == 404
    assert member.put("/api/v1/budgets/projects/shop", json={"monthly_usd": None}).status_code == 403

    seen = admin.get("/api/v1/budgets").json()
    assert seen["organization"]["spent_usd"] == 42.5
    assert [(p["project"], p["monthly_usd"]) for p in seen["projects"]] == [("bank", None), ("shop", 12.5)]
    theirs = member.get("/api/v1/budgets").json()
    assert theirs["organization"] is None
    assert [(p["project"], p["warning"], p["set_by"]) for p in theirs["projects"]] == [("shop", "reached", "admin")]
    assert member.get("/api/v1/budgets/warnings").json() == {"budgets": []}  # only an admin can do something about it
    assert "shop" in [b["project"] for b in admin.get("/api/v1/budgets/warnings").json()["budgets"]]


def test_the_audit_log_says_who_changed_people_and_connections_and_no_secret(tmp_path: Path) -> None:
    users = MemoryUserStore()
    users.create("admin", "Administrator", hash_password("s3cret-pw"), org_admin=True)
    container = Container(env={})
    container.user_store.override(providers.Object(UserStoreState(users)))
    container.source.override(providers.Object(TeamSource(tmp_path)))
    container.audit.override(providers.Object(AuditLog(MemoryAuditStore())))
    connections = Connections({"memory": MemoryConnections()}, "memory")
    container.connections.override(providers.Object(ConnectionsState(connections)))

    def signed_in(username: str) -> TestClient:
        client = TestClient(container.app(), base_url="http://127.0.0.1", headers={"X-Requested-By": "mfactory"})
        body: dict[str, str] = {"username": username, "password": "s3cret-pw"}
        assert client.post("/api/v1/auth/login", json=body).status_code == 200
        return client

    admin = signed_in("admin")
    for name in ("dana", "noa"):
        admin.post("/api/v1/users", json={"username": name, "password": "s3cret-pw"})
    admin.post("/api/v1/teams", json={"slug": "web"})
    admin.put("/api/v1/teams/web/members/dana", json={"admin": True})
    dana = signed_in("dana")
    dana.put("/api/v1/teams/web/members/noa", json={})
    laptop = dana.post("/api/v1/account/tokens", json={"name": "laptop", "expires_in_days": 7}).json()
    dana.post("/api/v1/desks", json={"name": "Shop", "projects": ["shop"], "users": ["noa"]})
    edit = {"name": "noa", "org_admin": True, "password": "0ther-pw", "accounts": {"github": "@Noa", "jira": ""}}
    for _ in range(2):  # the second time only the password is new: the form sends every field
        assert admin.patch("/api/v1/users/noa", json=edit).status_code == 200
    jira = {"url": "https://a.atlassian.net", "email": "a@b.c", "token": "t0ken"}
    admin.post("/api/v1/connections", json={"conn_id": "jira_main", "conn_type": "jira", "values": jira})
    for token in ("n3w", "***"):  # the second changes nothing
        admin.put("/api/v1/connections/jira_main", json={"values": {"token": token}})
    admin.delete("/api/v1/connections/jira_main")
    admin.delete("/api/v1/teams/web")
    assert dana.delete("/api/v1/teams/web").status_code == 403  # refused, so nothing changed

    assert dana.get("/api/v1/audit").status_code == 403
    answer = admin.get("/api/v1/audit")
    rows = [(e["username"], e["action"], e["target"], e["detail"]) for e in reversed(answer.json()["entries"])]
    assert rows == [
        ("admin", "user.add", "dana", {"name": "dana", "org_admin": False}),
        ("admin", "user.add", "noa", {"name": "noa", "org_admin": False}),
        ("admin", "team.add", "web", {"name": "web"}),
        ("admin", "team.member.add", "web/dana", {"admin": True}),
        ("dana", "team.member.add", "web/noa", {"admin": False}),
        ("dana", "token.add", "dana", {"token": "laptop", "expires": laptop["expires_at"][:10]}),
        ("dana", "desk.add", "Shop", {"projects": ["shop"], "teams": [], "users": ["noa"]}),
        ("admin", "account.change", "noa", {"github": {"from": "", "to": "noa"}}),
        ("admin", "user.change", "noa", {"org_admin": {"from": False, "to": True}}),
        ("admin", "user.password", "noa", {}),
        ("admin", "user.password", "noa", {}),
        ("admin", "connection.add", "jira_main", {"type": "jira", "store": "memory"}),
        ("admin", "connection.change", "jira_main", {"changed": ["token"], "store": "memory"}),
        ("admin", "connection.remove", "jira_main", {"store": "memory"}),
        ("admin", "team.remove", "web", {"name": "web", "members": ["dana", "noa"]}),
    ]
    assert not any(secret in answer.text for secret in ("t0ken", "n3w", "s3cret-pw", "0ther-pw", "mfp_"))


def test_a_job_desk_opens_its_projects_to_who_is_on_it(tmp_path: Path) -> None:
    users = MemoryUserStore()
    users.create("admin", "Administrator", hash_password("s3cret-pw"), org_admin=True)
    dana = users.create("dana", "Dana", hash_password("s3cret-pw"))
    noa = users.create("noa", "Noa", hash_password("s3cret-pw"))
    web = users.create_team("web", "Web")
    assert dana is not None and noa is not None and web is not None
    users.create_team("pay", "Pay")
    users.set_member(web.id, dana.id, admin=True)
    users.set_member(web.id, noa.id, admin=False)
    container = Container(env={})
    container.user_store.override(providers.Object(UserStoreState(users)))
    container.job_store.override(providers.Object(JobStoreState(MemoryJobStore())))
    container.source.override(providers.Object(TeamSource(tmp_path)))

    def signed_in(username: str) -> TestClient:
        client = TestClient(container.app(), base_url="http://127.0.0.1", headers={"X-Requested-By": "mfactory"})
        body: dict[str, str] = {"username": username, "password": "s3cret-pw"}
        assert client.post("/api/v1/auth/login", json=body).status_code == 200
        return client

    admin, lead, member = signed_in("admin"), signed_in("dana"), signed_in("noa")
    assert admin.post("/api/v1/jobs", json={"project": "bank", "title": "Broken"}).status_code == 201
    assert member.get("/api/v1/jobs/1").status_code == 404

    # A team's admin shares only what is theirs: the bank is another team's.
    wanted: dict[str, object] = {"name": "Money", "projects": ["bank"], "users": ["noa"]}
    assert lead.post("/api/v1/desks", json=wanted).status_code == 403
    desk = admin.post("/api/v1/desks", json=wanted).json()
    assert member.post("/api/v1/desks", json={"name": "Mine"}).status_code == 403

    [listed] = member.get("/api/v1/desks").json()["desks"]
    assert (listed["name"], listed["manage"]) == ("Money", False)
    assert [j["project"] for j in member.get(f"/api/v1/jobs?desk={desk['id']}").json()["jobs"]] == ["bank"]
    assert lead.get(f"/api/v1/jobs?desk={desk['id']}").status_code == 404
    # A job goes to someone who sees its project, and they find it across every desk.
    assert member.put("/api/v1/jobs/1/assignee", json={"username": "dana"}).status_code == 409
    given = admin.put("/api/v1/jobs/1/assignee", json={"username": "noa"}).json()
    assert (given["assignee"], given["assignee_name"], given["version"]) == ("noa", "Noa", 1)
    assert [j["id"] for j in member.get("/api/v1/jobs?assignee=me").json()["jobs"]] == [1]
    assert admin.get("/api/v1/jobs?assignee=me").json()["jobs"] == []

    moved = member.post("/api/v1/jobs/1/outcome", json={"step": "intake", "outcome": "ACCEPT"})
    assert moved.status_code == 200 and moved.json()["history"][0]["by"] == "user:noa"

    assert admin.put("/api/v1/jobs/1/assignee", json={"username": ""}).status_code == 200  # theirs would still show
    assert admin.put(f"/api/v1/desks/{desk['id']}", json=wanted | {"users": []}).status_code == 200
    assert member.get("/api/v1/jobs/1").status_code == 404


def test_a_job_that_waits_for_a_team_is_paused_and_theirs_until_it_goes_on(tmp_path: Path) -> None:
    users = MemoryUserStore()
    dana = users.create("dana", "Dana", hash_password("s3cret-pw"))
    omer = users.create("omer", "Omer", hash_password("s3cret-pw"))
    web = users.create_team("web", "Web")
    devops = users.create_team("devops", "DevOps")
    assert dana is not None and omer is not None and web is not None and devops is not None
    users.set_member(web.id, dana.id, admin=False)
    users.set_member(devops.id, omer.id, admin=False)
    store = MemoryJobStore()
    container = Container(env={})
    container.user_store.override(providers.Object(UserStoreState(users)))
    container.job_store.override(providers.Object(JobStoreState(store)))
    container.source.override(providers.Object(TeamSource(tmp_path)))

    def signed_in(username: str) -> TestClient:
        client = TestClient(container.app(), base_url="http://127.0.0.1", headers={"X-Requested-By": "mfactory"})
        body: dict[str, str] = {"username": username, "password": "s3cret-pw"}
        assert client.post("/api/v1/auth/login", json=body).status_code == 200
        return client

    author, ops = signed_in("dana"), signed_in("omer")
    for title in ("Broken", "Another"):
        assert author.post("/api/v1/jobs", json={"project": "shop", "title": title}).status_code == 201
    assert ops.get("/api/v1/jobs/1").status_code == 404

    wait: dict[str, str] = {"team": "devops", "reason": "needs DNS"}
    paused = author.put("/api/v1/jobs/1/waiting", json=wait).json()
    assert (paused["waiting_for"], paused["waiting_name"], paused["version"]) == ("team:devops", "DevOps", 1)
    # The team sees this job of the project and no other, and nothing moves it meanwhile.
    assert [j["id"] for j in ops.get("/api/v1/jobs?assignee=me").json()["jobs"]] == [1]
    assert [j["id"] for j in ops.get("/api/v1/jobs").json()["jobs"]] == [1]
    assert ops.get("/api/v1/jobs/2").status_code == 404
    assert store.claim("worker", ["agent"], 60).id == 2  # type: ignore[union-attr]

    def alerts(client: TestClient) -> list[tuple[str, str]]:
        return [(job["key"], job["need"]) for job in client.get("/api/v1/alerts").json()["jobs"]]

    assert alerts(ops) == [("MF-1", "wait")] and alerts(author) == []
    for note, need in (("the build failed. Trying again", []), ("no model key", [("MF-2", "stuck")])):
        store.release(2, "worker", note=note, run_after=datetime.now(UTC), attempts=0)
        assert alerts(author) == need and alerts(ops) == [("MF-1", "wait")]
        assert store.claim("worker", ["agent"], 60) is not None
    answer: dict[str, str] = {"step": "intake", "outcome": "ACCEPT"}
    assert author.post("/api/v1/jobs/1/outcome", json=answer).status_code == 409

    assert ops.post("/api/v1/jobs/1/continue", json={"text": "done, TTL 300"}).status_code == 200
    assert ops.get("/api/v1/jobs/1").status_code == 404
    assert "done, TTL 300" in author.get("/api/v1/jobs/1/files/waiting.md").text
    assert author.post("/api/v1/jobs/1/outcome", json=answer).status_code == 200
    assert alerts(ops) == []


def test_a_person_stops_a_job_and_the_log_says_who(tmp_path: Path) -> None:
    users = MemoryUserStore()
    for username in ("dana", "omer"):
        user = users.create(username, username.title(), hash_password("s3cret-pw"))
        team = users.create_team({"dana": "web", "omer": "pay"}[username], "")
        assert user is not None and team is not None
        users.set_member(team.id, user.id, admin=False)
    log = MemoryActivityStore()
    container = Container(env={})
    container.user_store.override(providers.Object(UserStoreState(users)))
    container.job_store.override(providers.Object(JobStoreState(MemoryJobStore(), activity=log)))
    container.source.override(providers.Object(TeamSource(tmp_path)))

    def signed_in(username: str) -> TestClient:
        client = TestClient(container.app(), base_url="http://127.0.0.1", headers={"X-Requested-By": "mfactory"})
        body: dict[str, str] = {"username": username, "password": "s3cret-pw"}
        assert client.post("/api/v1/auth/login", json=body).status_code == 200
        return client

    dana, omer = signed_in("dana"), signed_in("omer")
    for title in ("Retry uploads", "Retry the upload"):
        assert dana.post("/api/v1/jobs", json={"project": "shop", "title": title}).status_code == 201
    assert dana.put("/api/v1/jobs/2/waiting", json={"job": 1}).status_code == 200

    assert omer.post("/api/v1/jobs/2/stop", json={"reason": "no"}).status_code == 404
    assert dana.post("/api/v1/jobs/2/stop", json={}).status_code == 409  # it needs a reason
    stopped = dana.post("/api/v1/jobs/2/stop", json={"duplicate_of": 1}).json()
    assert (stopped["status"], stopped["waiting_for"], stopped["may_stop"]) == ("rejected", "", False)
    assert stopped["history"][-1] | {"at": ""} == {
        "step": "intake", "outcome": "STOP", "to": "rejected", "at": "", "reason": "duplicate of MF-1",
        "by": "user:dana", "by_name": "Dana", "skipped": False, "usage": None,
    }
    assert dana.post("/api/v1/jobs/2/stop", json={"reason": "again"}).status_code == 409
    assert [(a.username, a.via, a.action) for a in log.of_job(2)] == [
        ("dana", "page", "create"), ("dana", "page", "wait"), ("dana", "page", "stop"),
    ]


def test_a_finding_shows_to_who_sees_both_jobs_and_a_decision_is_theirs(tmp_path: Path) -> None:
    users = MemoryUserStore()
    for username in ("dana", "omer"):
        user = users.create(username, username.title(), hash_password("s3cret-pw"))
        team = users.create_team({"dana": "web", "omer": "pay"}[username], "")
        assert user is not None and team is not None
        users.set_member(team.id, user.id, admin=False)
    log, messages = MemoryActivityStore(), MemoryPlannerStore()
    container = Container(env={})
    container.user_store.override(providers.Object(UserStoreState(users)))
    container.job_store.override(providers.Object(JobStoreState(MemoryJobStore(), activity=log)))
    container.source.override(providers.Object(TeamSource(tmp_path)))
    container.planner.override(providers.Object(PlannerService(messages)))
    container.scans.override(providers.Object(Scans(messages, container.jobs(), 30)))
    findings = Findings(MemoryFindingStore(), container.jobs(), container.job_actions())
    container.findings.override(providers.Object(findings))
    tasks = Tasks(MemoryTaskStore(messages), container.people())
    container.tasks.override(providers.Object(tasks))

    def signed_in(username: str) -> TestClient:
        client = TestClient(container.app(), base_url="http://127.0.0.1", headers={"X-Requested-By": "mfactory"})
        body: dict[str, str] = {"username": username, "password": "s3cret-pw"}
        assert client.post("/api/v1/auth/login", json=body).status_code == 200
        return client

    def decide(client: TestClient, finding: int, decision: str) -> int:
        return client.post(f"/api/v1/planner/findings/{finding}/decision", json={"decision": decision}).status_code

    dana, omer = signed_in("dana"), signed_in("omer")
    for client, project, title in (
        (dana, "shop", "Retry uploads"), (dana, "shop", "Retry the upload"), (dana, "shop", "Show the retries"),
        (omer, "bank", "Retry payments"),
    ):
        assert client.post("/api/v1/jobs", json={"project": project, "title": title}).status_code == 201
    findings.report("duplicate", 2, 1, "Both ask for a retry on uploads.")
    findings.report("depends", 3, 1, "It shows what the other one counts.")
    findings.report("duplicate", 4, 1, "Both ask for a retry.")
    with pytest.raises(PlannerError, match="reported before"):
        findings.report("duplicate", 1, 2, "The same pair, the other way round.")

    seen = dana.get("/planner.json").json()
    assert (seen["open"], [(f["job"]["key"], f["other"]["key"], f["decisions"]) for f in seen["findings"]]) == (
        2, [("MF-3", "MF-1", ["hold", "dismiss"]), ("MF-2", "MF-1", ["hold", "stop", "dismiss"])],
    )
    assert omer.get("/planner.json").json()["findings"] == []  # he sees only one of the two jobs
    assert decide(omer, 3, "stop") == 404 and decide(dana, 3, "dismiss") == 404
    assert decide(dana, 2, "stop") == 409  # it is no duplicate
    assert decide(dana, 1, "stop") == 204 and decide(dana, 2, "hold") == 204
    assert decide(dana, 1, "dismiss") == 409  # decided
    stopped, held = (dana.get(f"/api/v1/jobs/{n}").json() for n in (2, 3))
    assert (stopped["status"], stopped["history"][-1]["reason"]) == ("rejected", "duplicate of MF-1")
    assert (held["waiting_for"], held["waiting_reason"]) == ("job:1", "depends on MF-1")
    assert [(a.username, a.via, a.action) for a in log.of_job(2) + log.of_job(3)] == [
        ("dana", "page", "create"), ("dana", "finding", "stop"),
        ("dana", "page", "create"), ("dana", "finding", "wait"),
    ]
    left = dana.get("/planner.json").json()
    assert (left["open"], {f["status"] for f in left["findings"]}) == (0, {"stopped", "held"})

    tasks.add("dana", "What waits for me?", Schedule("day", "08:30", tz="Europe/Paris"))
    (task,) = dana.get("/planner.json").json()["tasks"]
    assert (task["when"], task["enabled"], task["last"]) == ("every day at 08:30 (Europe/Paris)", True, None)
    path: str = f"/api/v1/planner/tasks/{task['id']}"
    assert omer.get("/planner.json").json()["tasks"] == [] and omer.delete(path).status_code == 404
    assert dana.patch(path, json={"enabled": False}).status_code == 204
    assert dana.get("/planner.json").json()["tasks"][0]["next_due"] is None
    assert dana.delete(path).status_code == 204 and dana.get("/planner.json").json()["tasks"] == []


def test_a_job_that_waits_for_another_job_goes_on_when_that_one_is_done(tmp_path: Path) -> None:
    container = Container(env={})
    container.job_store.override(providers.Object(JobStoreState(MemoryJobStore())))
    container.source.override(providers.Object(TeamSource(tmp_path)))
    client = TestClient(container.app(), base_url="http://127.0.0.1", headers={"X-Requested-By": "mfactory"})
    for title in ("Deploy", "Add the DNS record"):
        assert client.post("/api/v1/jobs", json={"project": "shop", "title": title}).status_code == 201

    paused = client.put("/api/v1/jobs/1/waiting", json={"job": 2}).json()
    assert (paused["waiting_for"], paused["waiting_name"], paused["waiting_job"]) == ("job:2", "MF-2 (shop)", 2)
    assert client.put("/api/v1/jobs/2/waiting", json={"job": 1}).status_code == 409  # neither would go on

    for step, outcome in (("intake", "ACCEPT"), ("spec", "DONE"), ("spec-approval", "MERGED")):
        assert client.post("/api/v1/jobs/2/outcome", json={"step": step, "outcome": outcome}).status_code == 200
    assert client.get("/api/v1/jobs/2").json()["status"] == "done"
    assert client.get("/api/v1/jobs/1").json()["waiting_for"] == ""


def test_a_job_waits_for_its_sub_jobs_and_gets_what_they_wrote(tmp_path: Path) -> None:
    users = MemoryUserStore()
    dana = users.create("dana", "Dana", hash_password("s3cret-pw"))
    omer = users.create("omer", "Omer", hash_password("s3cret-pw"))
    users.create("noa", "Noa", hash_password("s3cret-pw"))
    users.create("admin", "Administrator", hash_password("s3cret-pw"), org_admin=True)
    web = users.create_team("web", "Web")
    devops = users.create_team("devops", "DevOps")
    assert dana is not None and omer is not None and web is not None and devops is not None
    assert users.create_team("ciso", "CISO") is not None
    users.set_member(web.id, dana.id, admin=False)
    users.set_member(devops.id, omer.id, admin=False)
    container = Container(env={})
    container.user_store.override(providers.Object(UserStoreState(users)))
    container.job_store.override(providers.Object(JobStoreState(MemoryJobStore())))
    container.source.override(providers.Object(TeamSource(tmp_path)))

    def signed_in(username: str) -> TestClient:
        client = TestClient(container.app(), base_url="http://127.0.0.1", headers={"X-Requested-By": "mfactory"})
        body: dict[str, str] = {"username": username, "password": "s3cret-pw"}
        assert client.post("/api/v1/auth/login", json=body).status_code == 200
        return client

    author, ops, guest = signed_in("dana"), signed_in("omer"), signed_in("noa")
    desk = {"name": "DevOps", "projects": ["bank"], "teams": ["devops"], "users": ["noa"]}
    on_desk: str = f"/api/v1/jobs?desk={signed_in('admin').post('/api/v1/desks', json=desk).json()['id']}"
    request: dict[str, str] = {"project": "shop", "title": "New checkout", "text": "Take cards"}
    assert author.post("/api/v1/jobs", json=request).status_code == 201
    for title, team in (("DNS", "devops"), ("Security review", "ciso")):
        opened = author.post("/api/v1/jobs/1/sub-jobs", json={"title": title, "team": team})
        assert opened.status_code == 201
    assert (opened.json()["waiting_for"], opened.json()["waiting_name"]) == ("jobs:", "MF-2 DNS, MF-3 Security review")

    # The team finds its sub job on its desk, though the project is not there. A guest of the desk does not.
    assert [j["id"] for j in ops.get(on_desk).json()["jobs"]] == [2]
    assert guest.get(on_desk).json()["jobs"] == []

    # The team sees its sub job and the request it is for, not the parent; and a sub job opens none.
    mine = ops.get("/api/v1/jobs/2").json()
    assert (mine["parent"]["id"], mine["parent"]["text"], mine["outcomes"]) == (None, "Take cards", ["DONE", "REJECT"])
    assert ops.get("/api/v1/jobs/1").status_code == 404
    assert ops.post("/api/v1/jobs/2/sub-jobs", json={"title": "More"}).status_code == 409
    assert author.put("/api/v1/jobs/3/waiting", json={"job": 1}).status_code == 409  # neither would go on

    done: dict[str, str] = {"step": "answer", "outcome": "DONE"}
    assert ops.post("/api/v1/jobs/2/outcome", json=done | {"text": "TTL 300"}).status_code == 200
    assert author.get("/api/v1/jobs/1").json()["waiting_name"] == "MF-3 Security review"
    assert author.post("/api/v1/jobs/3/outcome", json=done | {"text": "No findings"}).status_code == 200
    assert author.get("/api/v1/jobs/1").json()["waiting_for"] == ""
    written: str = author.get("/api/v1/jobs/1/files/sub-jobs.md").text
    assert "TTL 300" in written and "No findings" in written


def test_the_most_urgent_job_comes_first_and_a_sub_job_starts_as_urgent_as_its_parent(tmp_path: Path) -> None:
    container = Container(env={})
    container.job_store.override(providers.Object(JobStoreState(MemoryJobStore())))
    container.source.override(providers.Object(TeamSource(tmp_path)))
    client = TestClient(container.app(), base_url="http://127.0.0.1", headers={"X-Requested-By": "mfactory"})
    for title, priority in (("Plain", {}), ("Hurry", {"priority": "high"})):
        made = client.post("/api/v1/jobs", json={"project": "shop", "title": title} | priority)
        assert made.status_code == 201
    for body in ({"title": "DNS"}, {"title": "Docs", "priority": "low"}):
        assert client.post("/api/v1/jobs/2/sub-jobs", json=body).status_code == 201

    assert client.put("/api/v1/jobs/1/priority", json={"priority": "now"}).status_code == 422
    assert client.put("/api/v1/jobs/1/priority", json={"priority": "urgent"}).json()["priority"] == "urgent"
    assert client.put("/api/v1/jobs/2/priority", json={"priority": "normal"}).status_code == 200
    assert client.put("/api/v1/jobs/1/effort", json={"effort": "max"}).status_code == 422
    assert client.put("/api/v1/jobs/1/effort", json={"effort": "low"}).json()["effort"] == "low"
    shown = {job["id"]: job["priority"] for job in client.get("/api/v1/jobs").json()["jobs"]}
    assert shown == {1: "urgent", 2: "normal", 3: "high", 4: "low"}  # the sub jobs keep what they had
    assert [job["id"] for job in client.get("/api/v1/alerts").json()["jobs"]] == [3, 4]  # the others are agents' work

    assert client.post("/api/v1/jobs/4/outcome", json={"step": "answer", "outcome": "DONE"}).status_code == 200
    assert client.put("/api/v1/jobs/4/priority", json={"priority": "high"}).status_code == 409
    assert client.put("/api/v1/jobs/4/effort", json={"effort": "high"}).status_code == 409


def test_the_approver_changes_what_is_proposed_and_the_owner_runs_their_pipe(tmp_path: Path) -> None:
    users = MemoryUserStore()
    dana = users.create("dana", "Dana", hash_password("s3cret-pw"))
    omer = users.create("omer", "Omer", hash_password("s3cret-pw"))
    web, pay = users.create_team("web", "Web"), users.create_team("pay", "Pay")
    assert dana is not None and omer is not None and web is not None and pay is not None
    users.set_member(web.id, dana.id, admin=False)
    users.set_member(pay.id, omer.id, admin=False)
    container = Container(env={})
    container.user_store.override(providers.Object(UserStoreState(users)))
    container.job_store.override(providers.Object(JobStoreState(MemoryJobStore())))
    container.source.override(providers.Object(TeamSource(tmp_path)))

    def signed_in(username: str) -> TestClient:
        client = TestClient(container.app(), base_url="http://127.0.0.1", headers={"X-Requested-By": "mfactory"})
        body: dict[str, str] = {"username": username, "password": "s3cret-pw"}
        assert client.post("/api/v1/auth/login", json=body).status_code == 200
        return client

    author, owner = signed_in("dana"), signed_in("omer")
    request: dict[str, str] = {"project": "shop", "title": "Export", "text": "Export invoices", "priority": "high"}
    author.post("/api/v1/jobs", json=request)
    spec = "The spec.\n```sub-jobs\n- project: bank\n  title: Endpoint\n- team: pay\n  title: Check it\n```"
    outcome = "/api/v1/jobs/1/outcome"
    author.post(outcome, json={"step": "intake", "outcome": "ACCEPT"})
    asked = author.post(outcome, json={"step": "spec", "outcome": "DONE", "text": spec}).json()
    assert [(p["title"], p["project"], p["team_name"]) for p in asked["proposed"]] == [
        ("Endpoint", "bank", "Pay"),
        ("Check it", "", "Pay"),
    ]

    def approve(project: str) -> Any:
        kept = [{"title": "Export endpoint", "text": "GET /exports", "project": project}]
        return author.post(outcome, json={"step": "spec-approval", "outcome": "APPROVE", "sub_jobs": kept})

    assert approve("other").status_code == 409  # only a project that was proposed
    approved = approve("bank").json()
    assert (approved["step"], approved["waiting_name"]) == ("build", "MF-2 Export endpoint (bank)")
    assert [(s["id"], s["project"], s["assignee_name"]) for s in approved["sub_jobs"]] == [(None, "bank", "Pay")]

    given = owner.get("/api/v1/jobs/2").json()
    assert (given["may_run_pipe"], given["priority"]) == (True, "high")  # as urgent as the job it is for
    assert author.put("/api/v1/jobs/2/pipe", json={}).status_code == 404  # not a job they see
    begun = owner.put("/api/v1/jobs/2/pipe", json={}).json()
    assert (begun["pipe"], begun["step"], begun["may_run_pipe"]) == ("default", "intake", False)
    assert begun["history"][-1]["by"] == "user:omer"
    assert author.get("/api/v1/jobs/1").json()["waiting_for"] == "jobs:"


def test_an_agents_policies_show_what_is_refused_and_where(tmp_path: Path) -> None:
    init_home(tmp_path)  # platform.toml, and policies/base.yaml
    (tmp_path / "policies" / "legal.yaml").write_text("teams: [legal]\nforbid:\n  - tools: [write_file, writ_file]\n")
    client = TestClient(build_app({"MFACTORY_HOME": str(tmp_path)}), base_url="http://127.0.0.1")

    tools = {row["tool"]: row for row in client.get("/api/v1/policies/agents/build").json()["tools"]}
    written = tools["write_file"]
    assert (written["status"], written["notes"][0]["where"]) == ("allowed", "the legal team's jobs")
    listing = client.get("/api/v1/policies").json()
    assert listing["mode"] == "enforce"  # a policy of a new home holds at once
    assert [p["name"] for p in listing["policies"]] == ["base", "legal"]
    assert listing["problems"] == ['policies/legal: no agent has a tool "writ_file"']

    (tmp_path / "policies" / "bad.yaml").write_text("forbid: yes\n")  # the dashboard's banner says so
    assert any("policies/bad.yaml" in p for p in client.get("/projects.json").json()["problems"])
