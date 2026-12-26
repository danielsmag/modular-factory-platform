"""The core library: settings, the dashboard's read models, and mfactory-init."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from threading import Lock
from time import sleep

import pytest
from alembic import command

from mfactory_core import EmptyDashboardSource, Planner, Settings
from mfactory_core.bundles import load_bundles
from mfactory_core.bundles.files import list_files, read_file
from mfactory_core.db.schema import DatabaseSchema
from mfactory_core.home import load_platform_settings
from mfactory_core.init import run as run_init
from mfactory_core.projects import build_project_loader, load_projects
from mfactory_core.projects.connections import GITHUB_ROLE, ProjectConnections


def test_allowed_hosts_come_from_the_environment() -> None:
    settings = Settings.from_env({"MFACTORY_API_ALLOWED_HOSTS": "api, 127.0.0.1", "MFACTORY_API_PORT": "9000"})
    assert settings.allowed_hosts == ("api", "127.0.0.1")
    assert settings.port == 9000
    assert Settings.from_env({}) == Settings()


def test_the_empty_source_has_nothing_to_show() -> None:
    source = EmptyDashboardSource()
    assert asdict(source.projects()) == {"projects": [], "plan_usage": None, "problems": []}
    assert asdict(source.queue()) == {"rows": [], "errors": []}
    assert source.planner() == Planner()


def test_empty_results_do_not_share_their_lists() -> None:
    assert EmptyDashboardSource().queue().rows is not EmptyDashboardSource().queue().rows


def test_init_writes_a_home_that_loads_and_keeps_it_on_the_next_run(tmp_path: Path) -> None:
    env: dict[str, str] = {"MFACTORY_HOME": str(tmp_path)}
    first: list[str] = run_init(env)
    assert "  created  platform.toml" in first and "  created  projects/example.yaml" in first
    assert ".env" in (tmp_path / ".gitignore").read_text().splitlines()
    assert not (tmp_path / ".env").exists() and not (tmp_path / "docker-compose.yaml").exists()
    assert load_platform_settings(tmp_path, {}).refresh.seconds == 60

    (tmp_path / "platform.toml").write_text("schema = 1\n")
    second: list[str] = run_init(env)
    assert not any("created" in line for line in second)
    assert (tmp_path / "platform.toml").read_text() == "schema = 1\n"


def test_a_project_names_its_connections_and_they_are_found_by_its_repository(tmp_path: Path) -> None:
    (tmp_path / "projects").mkdir()
    (tmp_path / "projects" / "all.yaml").write_text(
        "projects:\n  web:\n    repo: acme/web\n    connections: {github: github_acme}\n  solo:\n    repo: acme/solo\n"
    )
    named = ProjectConnections(tmp_path, build_project_loader(tmp_path))

    assert named.for_repo("Acme/Web", GITHUB_ROLE) == named.for_project("web", GITHUB_ROLE) == "github_acme"
    assert named.for_repo("acme/solo", GITHUB_ROLE) is None


def test_a_bundle_declares_projects_next_to_the_ones_in_projects(tmp_path: Path) -> None:
    (tmp_path / "projects").mkdir()
    (tmp_path / "projects" / "solo.yaml").write_text("projects:\n  solo:\n    repo: acme/solo\n")
    bundle: Path = tmp_path / "bundles" / "acme"
    bundle.mkdir(parents=True)
    (bundle / "bundle.yaml").write_text(
        "connections: {github: github_acme}\ndefault_pipe: hotfix\n"
        "projects:\n  api:\n    repo: acme/api\n  web:\n    repo: acme/web\n  again:\n    repo: Acme/Solo\n"
    )
    (tmp_path / "bundles" / "_example").mkdir()

    found = load_projects(tmp_path)

    assert {n: s.bundle for n, s in found.subscriptions.items()} == {"solo": None, "api": "acme", "web": "acme"}
    assert found.bundles.bundles["acme"].connections == {"github": "github_acme"}
    assert found.problems == (
        'bundles/acme/bundle.yaml: project "again" follows Acme/Solo, '
        'which project "solo" in projects/solo.yaml already follows',
    )


def test_a_bundle_project_may_name_owners(tmp_path: Path) -> None:
    folder: Path = tmp_path / "bundles" / "acme"
    folder.mkdir(parents=True)
    (folder / "bundle.yaml").write_text("projects:\n  api:\n    repo: acme/api\n    owners: [octocat, not_a_handle]\n")

    found = load_bundles(tmp_path)

    assert "acme" not in found.bundles
    assert any("owners[1]" in problem for problem in found.problems)

    (folder / "bundle.yaml").write_text("projects:\n  api:\n    repo: acme/api\n    owners: [octocat]\n")

    assert load_bundles(tmp_path).bundles["acme"].projects["api"]["owners"] == ["octocat"]


def test_a_bundle_lists_its_files_and_serves_only_those(tmp_path: Path) -> None:
    folder: Path = tmp_path / "bundles" / "acme"
    (folder / "pipes").mkdir(parents=True)
    (folder / "bundle.yaml").write_text("projects:\n  api:\n    repo: acme/api\n")
    (folder / "pipes" / "hotfix.yaml").write_text("name: hotfix\n")
    (folder / "pipes" / "__pycache__").mkdir()
    (folder / "pipes" / "__pycache__" / "x.pyc").write_bytes(b"\0")
    (tmp_path / "secret.txt").write_text("outside")
    bundle = load_bundles(tmp_path).bundles["acme"]

    assert [f.path for f in list_files(bundle)] == ["bundle.yaml", "pipes/hotfix.yaml"]
    assert read_file(bundle, "pipes/hotfix.yaml") == b"name: hotfix\n"
    assert read_file(bundle, "../../secret.txt") is None
    assert read_file(bundle, "pipes/__pycache__/x.pyc") is None


def test_one_process_upgrades_the_schema_one_thread_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    running = Lock()
    overlaps: list[bool] = []

    def upgrade(*_: object) -> None:
        alone = running.acquire(blocking=False)
        overlaps.append(not alone)
        sleep(0.01)
        if alone:
            running.release()

    monkeypatch.setattr(command, "upgrade", upgrade)
    with ThreadPoolExecutor(4) as threads:
        list(threads.map(lambda _: DatabaseSchema("postgresql://db/mfactory").upgrade(), range(4)))
    assert overlaps == [False] * 4
