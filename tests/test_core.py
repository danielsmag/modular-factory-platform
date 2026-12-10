"""The core library: settings, the dashboard's read models, and mfactory-init."""

from dataclasses import asdict
from pathlib import Path

from mfactory_core import EmptyDashboardSource, Planner, Settings
from mfactory_core.home import load_platform_settings
from mfactory_core.init import run as run_init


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
