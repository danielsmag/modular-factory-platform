"""The release's PyPI wheels: each project stamped with the version and pinned to the others."""

import importlib.util
import shutil
import tomllib
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT: Path = Path(__file__).resolve().parent.parent


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("stamp_release", ROOT / "scripts" / "stamp_release.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def copy_packages(tree: Path, names: tuple[str, ...]) -> None:
    """The real pyproject.toml of each package, so the test breaks if one is written in a way the script cannot read."""
    for name in names:
        (tree / "packages" / name).mkdir(parents=True)
        shutil.copy(ROOT / "packages" / name / "pyproject.toml", tree / "packages" / name / "pyproject.toml")


def test_a_release_stamps_each_published_package_and_pins_them_to_each_other(tmp_path: Path) -> None:
    stamp_release = load_script()
    copy_packages(tmp_path, stamp_release.PUBLISHED)
    before: dict[str, Any] = tomllib.loads((ROOT / "packages" / "agents" / "pyproject.toml").read_text())

    assert stamp_release.stamp(tmp_path, "1.2.3") == ["sdk", "core", "agents", "cli"]

    after: dict[str, dict[str, Any]] = {
        name: tomllib.loads((tmp_path / "packages" / name / "pyproject.toml").read_text())["project"]
        for name in stamp_release.PUBLISHED
    }
    assert {name: project["version"] for name, project in after.items()} == dict.fromkeys(after, "1.2.3")
    assert after["core"]["name"] == "mfactory-core"  # a project's own name is not a dependency
    assert "mfactory-sdk==1.2.3" in after["core"]["dependencies"]
    assert "pyyaml>=6" in after["agents"]["dependencies"] and "mfactory-core==1.2.3" in after["agents"]["dependencies"]
    assert after["agents"]["optional-dependencies"] == before["project"]["optional-dependencies"]  # extras untouched
    # The brackets of `mfactory-agents[run]` sit inside the dependency list the script has to read whole.
    assert set(after["cli"]["dependencies"]) == {"mfactory-agents[run]==1.2.3", "mfactory-core==1.2.3"}

    older = tmp_path / "older-tag"  # a release from before core, agents and cli were published
    copy_packages(older, ("sdk",))
    assert stamp_release.stamp(older, "0.9.0") == ["sdk"]
