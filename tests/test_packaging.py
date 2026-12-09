"""The `mfactory` distribution lists every library the packages it is built from need."""

import tomllib
from pathlib import Path

ROOT: Path = Path(__file__).resolve().parent.parent
BUILT_FROM: tuple[str, ...] = ("core", "connections", "cli", "api")


def _load(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _requirements(project: dict) -> set[str]:
    extras = [spec for specs in project.get("optional-dependencies", {}).values() for spec in specs]
    return {spec for spec in [*project.get("dependencies", []), *extras] if not spec.startswith("mfactory-")}


def test_distribution_declares_what_its_packages_need():
    declared: set[str] = _requirements(_load(ROOT / "packaging/mfactory/pyproject.toml")["project"])
    for name in BUILT_FROM:
        needed: set[str] = _requirements(_load(ROOT / "packages" / name / "pyproject.toml")["project"])
        missing: list[str] = sorted(needed - declared)
        assert not missing, f"packaging/mfactory/pyproject.toml is missing {missing} (needed by {name})"
