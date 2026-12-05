"""The core library: settings and the dashboard's read models."""

from dataclasses import asdict

from mfactory_core import EmptyDashboardSource, Planner, Settings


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
