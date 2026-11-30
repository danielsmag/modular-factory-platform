"""The repository's layout: every component has its folder, and the frontend is complete."""

import re
from pathlib import Path

ROOT: Path = Path(__file__).resolve().parent.parent
PACKAGES: tuple[str, ...] = ("core", "cli", "mcp", "executors", "store", "worker", "api", "evals")
FOLDERS: tuple[str, ...] = ("plugin", "deploy", "docs", "tests")
WEB: tuple[str, ...] = ("dashboard.html", "dashboard.js", "dashboard.css", "dag.js", "markdown.js")


def test_every_package_has_a_readme():
    for name in PACKAGES:
        assert (ROOT / "packages" / name / "README.md").is_file(), f"packages/{name}/README.md is missing"


def test_every_top_level_folder_has_a_readme():
    for name in FOLDERS:
        assert (ROOT / name / "README.md").is_file(), f"{name}/README.md is missing"


def test_the_frontend_is_complete():
    for name in WEB:
        assert (ROOT / "web" / name).is_file(), f"web/{name} is missing"


def test_the_version_file_is_a_plain_version():
    assert re.fullmatch(r"\d+\.\d+\.\d+", (ROOT / "VERSION").read_text().strip())
