"""The repository's layout: every component has its folder, and the frontend is complete."""

import re
from pathlib import Path

ROOT: Path = Path(__file__).resolve().parent.parent
PACKAGES: tuple[str, ...] = ("sdk", "core", "cli", "mcp", "executors", "store", "worker", "api", "evals")
SKELETONS: tuple[str, ...] = ("cli", "mcp", "executors", "store", "worker", "evals")
FOLDERS: tuple[str, ...] = ("plugin", "deploy", "docs", "tests")
WEB: tuple[str, ...] = (
    "index.html",
    "package.json",
    "Dockerfile",
    "src/main.tsx",
    "src/App.tsx",
    "src/legacy/dashboard.ts",
    "src/lib/dag.ts",
    "src/lib/markdown.ts",
    "src/styles/dashboard.css",
)


def test_every_package_has_a_readme():
    for name in PACKAGES:
        assert (ROOT / "packages" / name / "README.md").is_file(), f"packages/{name}/README.md is missing"


def test_every_top_level_folder_has_a_readme():
    for name in FOLDERS:
        assert (ROOT / name / "README.md").is_file(), f"{name}/README.md is missing"


def test_the_core_package_is_complete():
    for name in (
        "pyproject.toml",
        "src/mfactory_core/settings.py",
        "src/mfactory_core/dashboard.py",
        "src/mfactory_core/pipes/__init__.py",
        "src/mfactory_core/pipes/schema/pipe.schema.json",
        "src/mfactory_core/pipes/builtin/default.yaml",
    ):
        assert (ROOT / "packages" / "core" / name).is_file(), f"packages/core/{name} is missing"


def test_every_skeleton_package_is_complete():
    for name in SKELETONS:
        for file in ("pyproject.toml", f"src/mfactory_{name}/__init__.py"):
            assert (ROOT / "packages" / name / file).is_file(), f"packages/{name}/{file} is missing"


def test_the_api_package_is_complete():
    for name in ("pyproject.toml", "Dockerfile", "src/mfactory_api/app.py", "src/mfactory_api/__main__.py"):
        assert (ROOT / "packages" / "api" / name).is_file(), f"packages/api/{name} is missing"


def test_the_frontend_is_complete():
    for name in WEB:
        assert (ROOT / "web" / name).is_file(), f"web/{name} is missing"


def test_the_uv_workspace_is_locked():
    assert (ROOT / "uv.lock").is_file(), "uv.lock is missing: run `uv sync --all-packages`"


def test_the_version_file_is_a_plain_version():
    assert re.fullmatch(r"\d+\.\d+\.\d+", (ROOT / "VERSION").read_text().strip())
