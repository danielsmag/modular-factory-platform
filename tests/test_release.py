"""The wheel a release publishes as mfactory-cli: core and agents bundled in, the SDK pinned."""

import importlib.util
import re
import shutil
import tomllib
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT: Path = Path(__file__).resolve().parent.parent


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("bundle_cli", ROOT / "scripts" / "bundle_cli.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def package_project(package: str) -> dict[str, Any]:
    return tomllib.loads((ROOT / "packages" / package / "pyproject.toml").read_text())["project"]


def test_the_cli_wheel_bundles_core_and_agents_and_depends_on_the_sdk_at_its_own_version(tmp_path: Path) -> None:
    bundle_cli = load_script()
    bundle_cli.bundle(ROOT, "1.2.3", tmp_path / "cli")

    project: dict[str, Any] = tomllib.loads((tmp_path / "cli" / "pyproject.toml").read_text())["project"]
    assert (project["name"], project["version"], project["requires-python"]) == ("mfactory-cli", "1.2.3", ">=3.12")
    assert project["scripts"] == {"mfactory-cli": "mfactory_cli.__main__:main"}  # not core's mfactory-init

    # It depends on the SDK at its own version, on what core, agents and agents' `run` extra need, and on
    # no project that pip could not find on PyPI.
    dependencies: set[str] = set(project["dependencies"])
    needed: set[str] = {
        *package_project("core")["dependencies"],
        *package_project("agents")["dependencies"],
        *package_project("agents")["optional-dependencies"]["run"],
    } - {"mfactory-sdk", "mfactory-core"}
    assert "mfactory-sdk==1.2.3" in dependencies and needed <= dependencies
    names: set[str] = {re.split(r"[=<>!~\[; ]", requirement)[0] for requirement in dependencies}
    assert {name for name in names if name.startswith("mfactory")} == {"mfactory-sdk"}

    # The three source trees, with the data files that are not Python.
    for path in (
        "mfactory_cli/__main__.py",
        "mfactory_core/db/migrations/versions/0002_create_mfactory_agents.py",
        "mfactory_core/home_starter/agents/_example/agent.yaml",
        "mfactory_agents/schema/agent.schema.json",
        "mfactory_agents/builtin/reviewer/agent.yaml",
    ):
        assert (tmp_path / "cli" / "src" / path).is_file(), path
    assert (tmp_path / "cli" / "README.md").is_file() and not list((tmp_path / "cli").rglob("__pycache__"))

    # A requirement on a project that is neither bundled nor published would make the wheel uninstallable.
    fake: Path = tmp_path / "fake"
    for package in ("sdk", "core", "agents", "cli"):
        (fake / "packages" / package).mkdir(parents=True)
        shutil.copy(ROOT / "packages" / package / "pyproject.toml", fake / "packages" / package / "pyproject.toml")
    cli_pyproject: Path = fake / "packages" / "cli" / "pyproject.toml"
    cli_pyproject.write_text(cli_pyproject.read_text().replace('"mfactory-core"', '"mfactory-core", "mfactory-api"', 1))
    with pytest.raises(SystemExit, match="mfactory-api"):
        bundle_cli.bundle(fake, "1.2.3", tmp_path / "refused")
    assert not (tmp_path / "refused").exists()
