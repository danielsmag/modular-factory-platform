"""The core library: settings, the dashboard's read models, and mfactory-init."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from threading import Lock
from time import sleep

import pytest
from alembic import command

from mfactory_core import EmptyDashboardSource, Planner, Settings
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


def test_a_home_that_still_has_bundles_is_told_they_are_not_read(tmp_path: Path) -> None:
    (tmp_path / "bundles" / "_example").mkdir(parents=True)
    assert load_projects(tmp_path).problems == ()

    (tmp_path / "bundles" / "acme").mkdir()

    assert load_projects(tmp_path).problems == ("bundles/ is no longer read: move its projects to projects/",)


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
