"""The home repository and its project subscriptions, in YAML or Python."""

from pathlib import Path
from textwrap import dedent

import pytest

from mfactory_core.home import HomeError, find_home, init_home, load_platform_settings
from mfactory_core.projects import Project, ProjectDefinitionError, ProjectNotFoundError, load_projects

PAYMENTS_YAML = """
projects:
  payments-api:
    repo: acme/payments-api
    description: Card payments.
    tags: [backend, pci]
    teams: [acme/payments]
    owners: [dana, yossi]
"""

WEB_PY = """
from mfactory_core.projects import Project

for name in ("web", "admin"):
    Project(f"acme/{name}", tags=["frontend"], teams=["acme/web"], owners=["noa"])
"""


def write(home: Path, name: str, text: str) -> Path:
    path: Path = home / "projects" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dedent(text).lstrip())
    return path


# ---- Subscriptions ---------------------------------------------------------


def test_yaml_and_python_subscriptions_load_side_by_side(tmp_path: Path) -> None:
    write(tmp_path, "payments.yaml", PAYMENTS_YAML)
    write(tmp_path, "web.py", WEB_PY)
    found = load_projects(tmp_path)
    assert found.problems == ()
    assert list(found.subscriptions) == ["payments-api", "web", "admin"]
    payments = found.get("payments-api")
    assert (payments.org, payments.url, payments.file) == (
        "acme",
        "https://github.com/acme/payments-api",
        "projects/payments.yaml",
    )
    assert (payments.tags, payments.teams, payments.owners) == (
        ("backend", "pci"),
        ("acme/payments",),
        ("dana", "yossi"),
    )
    assert found.get("admin").branch is None


def test_a_project_named_twice_or_a_repo_followed_twice_names_both_files(tmp_path: Path) -> None:
    write(tmp_path, "payments.yaml", PAYMENTS_YAML)
    write(
        tmp_path,
        "again.yaml",
        "projects:\n  payments-api: { repo: acme/other }\n  cards: { repo: ACME/Payments-API }\n",
    )
    found = load_projects(tmp_path)
    assert found.get("payments-api").repo == "acme/other"  # files load in name order: again.yaml first
    assert found.problems == ('projects/payments.yaml: project "payments-api" is also declared in projects/again.yaml',)
    assert "cards" in found.subscriptions  # payments.yaml lost on its name, so ACME/Payments-API is followed once


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ("repo: acme", "repo must be owner/name, as on GitHub"),
        ("repo: acme/web\n    owners: [bad_name]", "owners[0] must be a GitHub username"),
        ("repo: acme/web\n    teams: [web]", "teams[0] must be org/team-slug"),
        ("repo: acme/web\n    tags: [Front End]", "tags[0] must be lowercase letters"),
        ("repo: acme/web\n    owner: [noa]", "owner"),
        ("description: no repo", "repo"),
    ],
)
def test_a_subscription_is_checked_against_the_schema(tmp_path: Path, fields: str, expected: str) -> None:
    write(tmp_path, "bad.yaml", f"projects:\n  web:\n    {fields}\n")
    found = load_projects(tmp_path)
    assert found.subscriptions == {}
    [problem] = found.problems
    assert problem.startswith("projects/bad.yaml: projects.web") and expected in problem, problem


def test_a_broken_file_breaks_only_itself_and_helpers_are_skipped(tmp_path: Path) -> None:
    write(tmp_path, "payments.yaml", PAYMENTS_YAML)
    write(tmp_path, "crash.py", "raise ValueError('bad file')\n")
    write(tmp_path, "_helpers.py", "raise ValueError('a helper is never loaded on its own')\n")
    write(tmp_path, "twice.py", WEB_PY + 'Project("acme/web")\n')
    found = load_projects(tmp_path)
    assert list(found.subscriptions) == ["payments-api"]
    assert "projects/crash.py: ValueError (line 1): bad file" in found.problems
    assert any("twice.py" in p and 'project "web" is created twice' in p for p in found.problems)
    with pytest.raises(ProjectNotFoundError, match="Projects: payments-api"):
        found.get("web")


def test_a_python_subscription_file_cannot_read_a_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MFACTORY_GITHUB_TOKEN", "ghp_secret")
    write(
        tmp_path,
        "env.py",
        """
        import os
        from mfactory_core.projects import Project
        Project("acme/web", description=os.environ.get("MFACTORY_GITHUB_TOKEN", "unseen"))
        """,
    )
    assert load_projects(tmp_path).get("web").description == "unseen"


def test_a_python_file_can_import_a_helper_next_to_it(tmp_path: Path) -> None:
    write(tmp_path, "_teams.py", 'WEB = ["acme/web"]\n')
    write(
        tmp_path,
        "web.py",
        'from _teams import WEB\nfrom mfactory_core.projects import Project\nProject("acme/web", teams=WEB)\n',
    )
    assert load_projects(tmp_path).get("web").teams == ("acme/web",)


def test_outside_the_loader_a_project_is_a_plain_object() -> None:
    project = Project("acme/Docs-Site", tags=["docs"])
    assert (project.name, project.declaration()) == ("docs-site", {"repo": "acme/Docs-Site", "tags": ["docs"]})
    with pytest.raises(ProjectDefinitionError, match=r'tags must be a list, as tags=\["docs"\]'):
        Project("acme/web", tags="docs")  # type: ignore[arg-type]


# ---- The home repository ---------------------------------------------------


def test_init_writes_a_home_whose_example_loads(tmp_path: Path) -> None:
    created = [r.path for r in init_home(tmp_path) if r.created]
    assert created == [".gitignore", "platform.toml", "projects/_example.py", "projects/example.yaml"]
    assert [r.created for r in init_home(tmp_path)] == [False] * 4
    assert load_platform_settings(tmp_path).server.port == 4747
    assert list(load_projects(tmp_path).subscriptions) == ["hello-world"]
    (tmp_path / "projects/_example.py").rename(tmp_path / "projects/example.py")
    found = load_projects(tmp_path)
    assert found.problems == ()
    assert set(found.subscriptions) == {"hello-world", "web", "admin", "docs-site", "payments-api"}


def test_the_home_is_found_by_the_variable_or_upward(tmp_path: Path) -> None:
    init_home(tmp_path)
    inner: Path = tmp_path / "projects"
    assert find_home(inner, {}) == tmp_path.resolve()
    assert find_home(Path("/"), {"MFACTORY_HOME": str(tmp_path)}) == tmp_path.resolve()
    with pytest.raises(HomeError, match="Run `mfactory home init`"):
        find_home(tmp_path.parent, {})
    with pytest.raises(HomeError, match="does not exist"):
        find_home(tmp_path, {"MFACTORY_HOME": str(tmp_path / "nowhere")})


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("[server]\nport = '80'\n", "server.port must be a whole number"),
        ("[server]\nprot = 80\n", "server.prot is not a setting. In [server]: host, port"),
        ("[jira]\nurl = 'x'\n", "[jira] is not a section. Sections: server, github, refresh"),
        ("schema = 2\n", "this version reads schema = 1"),
    ],
)
def test_a_wrong_platform_setting_names_the_key(tmp_path: Path, text: str, expected: str) -> None:
    (tmp_path / "platform.toml").write_text(text)
    with pytest.raises(HomeError, match=expected.replace("[", r"\[").replace("]", r"\]")):
        load_platform_settings(tmp_path)
