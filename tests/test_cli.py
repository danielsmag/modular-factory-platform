"""The mfactory commands: init, pipes and settings."""

import json
from pathlib import Path

import yaml
from click.testing import CliRunner

from mfactory_cli.__main__ import cli
from mfactory_core.config import LOCAL_SETTINGS_FILE, SETTINGS_FILE

STARTER: tuple[str, ...] = (
    "factory/.gitignore",
    "factory/pipes/_example.py",
    "factory/pipes/hotfix.yaml",
    LOCAL_SETTINGS_FILE,
    SETTINGS_FILE,
    "factory/steps/__init__.py",
)


def run(repo: Path, *argv: str, env: dict[str, str] | None = None) -> tuple[int, str, str]:
    """Exit code, stdout and stderr. ``env`` replaces the process's environment for the command."""
    result = CliRunner().invoke(cli, ["-C", str(repo), *argv], obj=env or {})
    if result.exception is not None and not isinstance(result.exception, SystemExit):
        raise result.exception
    return result.exit_code, result.stdout, result.stderr


def test_init_writes_the_starter_files_and_never_overwrites(tmp_path: Path) -> None:
    code, out, _ = run(tmp_path, "init")
    assert code == 0
    for relative in STARTER:
        assert (tmp_path / relative).is_file(), relative
        assert f"created  {relative}" in out
    assert "factory.local.toml" in (tmp_path / "factory/.gitignore").read_text()

    (tmp_path / SETTINGS_FILE).write_text("# mine\n")
    code, out, _ = run(tmp_path, "init")
    assert code == 0 and "nothing changed" in out
    assert (tmp_path / SETTINGS_FILE).read_text() == "# mine\n"


def test_init_puts_back_a_missing_file(tmp_path: Path) -> None:
    run(tmp_path, "init")
    (tmp_path / "factory/pipes/hotfix.yaml").unlink()
    _, out, _ = run(tmp_path, "init")
    assert "created  factory/pipes/hotfix.yaml" in out and "kept     factory/factory.toml" in out


def test_after_init_the_pipes_load_with_no_problems(tmp_path: Path) -> None:
    run(tmp_path, "init")
    code, out, err = run(tmp_path, "pipes", "list")
    assert (code, err) == (0, "")
    assert "default *" in out and "factory/pipes/hotfix.yaml" in out
    assert run(tmp_path, "pipes", "validate")[0] == 0


def test_the_python_example_works_once_renamed(tmp_path: Path) -> None:
    run(tmp_path, "init")
    pipes: Path = tmp_path / "factory" / "pipes"
    (pipes / "_example.py").rename(pipes / "example.py")
    code, out, err = run(tmp_path, "pipes", "validate")
    assert (code, err) == (0, "")
    assert "ok     factory/pipes/example.py (python): docs-change, web-change" in out


def test_validate_fails_on_a_broken_file_and_marks_it(tmp_path: Path) -> None:
    run(tmp_path, "init")
    (tmp_path / "factory/pipes/broken.yaml").write_text("pipes:\n  broken: { extends: nowhere }\n")
    code, out, err = run(tmp_path, "pipes", "validate")
    assert code == 1
    assert "error  factory/pipes/broken.yaml" in out and "ok     factory/pipes/hotfix.yaml" in out
    assert 'extends "nowhere"' in err
    assert run(tmp_path, "pipes", "list")[0] == 0  # listing still works, with the problem on stderr


def test_validate_fails_on_a_pipe_whose_graph_is_broken(tmp_path: Path) -> None:
    run(tmp_path, "init")
    (tmp_path / "factory/pipes/typo.yaml").write_text(
        "pipes:\n  typo:\n    extends: factory:default\n    steps:\n      spec: { on: { DONE: biuld } }\n"
    )
    code, out, err = run(tmp_path, "pipes", "validate")
    assert code == 1
    assert "error  factory/pipes/typo.yaml" in out
    assert 'the DONE edge points at unknown step "biuld"' in err


def test_show_prints_a_pipe_as_yaml_or_json(tmp_path: Path) -> None:
    run(tmp_path, "init")
    code, out, _ = run(tmp_path, "pipes", "show", "hotfix")
    assert code == 0 and "  hotfix:\n" in out and "enabled: false" in out
    code, out, _ = run(tmp_path, "pipes", "show", "hotfix", "--format", "json")
    document = json.loads(out)
    assert document["file"] == "factory/pipes/hotfix.yaml"
    assert document["pipes"]["hotfix"]["steps"]["spec"]["enabled"] is False


def test_show_without_a_name_uses_the_default_setting(tmp_path: Path) -> None:
    run(tmp_path, "init")
    run(tmp_path, "settings", "set", "pipes.default", "hotfix")
    assert "  hotfix:\n" in run(tmp_path, "pipes", "show")[1]
    code, _, err = run(tmp_path, "pipes", "show", "nope")
    assert code == 2 and 'no pipe is named "nope"' in err


def test_settings_show_says_where_each_value_comes_from(tmp_path: Path) -> None:
    run(tmp_path, "init")
    run(tmp_path, "settings", "set", "pipes.load_timeout_seconds", "30", "--local")
    code, out, _ = run(tmp_path, "settings", env={"MFACTORY_PIPES_FOLDER": "elsewhere"})
    assert code == 0
    assert "MFACTORY_PIPES_FOLDER" in out and LOCAL_SETTINGS_FILE in out and "default" in out
    assert run(tmp_path, "settings", "get", "pipes.load_timeout_seconds")[1] == "30.0\n"


def test_settings_set_warns_when_a_later_layer_wins(tmp_path: Path) -> None:
    run(tmp_path, "settings", "set", "pipes.folder", "a", "--local")
    code, _, err = run(tmp_path, "settings", "set", "pipes.folder", "b")
    assert code == 0 and f"{LOCAL_SETTINGS_FILE} overrides it" in err


def test_a_bad_setting_is_an_error_not_a_traceback(tmp_path: Path) -> None:
    code, _, err = run(tmp_path, "settings", "set", "pipes.colour", "red")
    assert code == 2 and err.startswith("Error: pipes.colour is not a setting")
    (tmp_path / "factory").mkdir(exist_ok=True)
    (tmp_path / SETTINGS_FILE).write_text("[pipes]\nfolder = 3\n")
    code, _, err = run(tmp_path, "pipes", "list")
    assert code == 2 and "factory/factory.toml" in err


# ---- home and projects -----------------------------------------------------


def test_home_init_then_projects_list_and_filters(tmp_path: Path) -> None:
    code, out, _ = run(tmp_path, "home", "init")
    assert code == 0 and "created  platform.toml" in out
    compose = yaml.safe_load((tmp_path / "docker-compose.yml").read_text())
    pinned: str = (Path(__file__).parent.parent / "VERSION").read_text().strip()
    assert compose["services"]["mfactory"]["environment"]["MFACTORY_VERSION"] == pinned
    assert "MFACTORY_FERNET_KEY=" in (tmp_path / ".env").read_text()
    assert ".env" in (tmp_path / ".gitignore").read_text().splitlines()
    (tmp_path / "projects/_example.py").rename(tmp_path / "projects/acme.py")

    code, out, err = run(tmp_path, "projects", "list")
    assert (code, err) == (0, "")
    assert "payments-api  acme/payments-api" in out and "hello-world" in out

    out = run(tmp_path, "projects", "list", "--team", "acme/web", "--tag", "frontend")[1]
    assert [line.split()[0] for line in out.splitlines()[1:]] == ["web", "admin", "docs-site"]
    found = json.loads(run(tmp_path, "projects", "list", "--owner", "DANA", "--json")[1])
    assert [p["name"] for p in found["projects"]] == ["payments-api"]
    assert run(tmp_path, "projects", "list", "--org", "nobody")[1] == "No projects match.\n"


def test_projects_validate_exits_1_on_a_problem_and_2_without_a_home(tmp_path: Path) -> None:
    home: Path = tmp_path / "home"
    run(tmp_path, "home", "init", str(home))
    assert run(home, "projects", "validate")[0] == 0
    (home / "projects/bad.yaml").write_text("projects:\n  web: { repo: acme }\n")
    code, out, err = run(home, "projects", "validate")
    assert code == 1
    assert "error  projects/bad.yaml" in out and "repo must be owner/name" in err

    code, _, err = run(tmp_path / "elsewhere", "projects", "list")
    assert code == 2 and "Run `mfactory home init`" in err
    assert run(tmp_path / "elsewhere", "projects", "list", env={"MFACTORY_HOME": str(home)})[0] == 0


def test_start_serves_the_api_and_the_web_page_on_one_port(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from mfactory_api import build_app
    from mfactory_cli.commands.start import plan_start
    from mfactory_core.home import init_home

    home: Path = tmp_path / "home"
    init_home(home)
    (home / "platform.toml").write_text("schema = 1\n[server]\nport = 9100\n")
    web: Path = tmp_path / "dist"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<title>factory</title>")
    (web / "assets" / "app-1a2b.js").write_text("console.log(1)")

    plan = plan_start(
        home, {"MFACTORY_GITHUB_TOKEN": "t"}, host=None, port=None, web_dir=None, web=True, default_web=web
    )
    assert (plan.url, plan.web_dir, plan.notes) == ("http://127.0.0.1:9100", web.resolve(), [])
    assert plan.env["MFACTORY_HOME"] == str(home)

    client = TestClient(build_app(plan.env), base_url="http://127.0.0.1")
    page = client.get("/")
    assert page.text == "<title>factory</title>" and page.headers["cache-control"] == "no-store"
    assert client.get("/assets/app-1a2b.js").headers["cache-control"] == "public, max-age=31536000, immutable"
    assert client.get("/api/v1/health").json()["status"] == "ok"  # API routes win over files

    bare = plan_start(home, {}, host="0.0.0.0", port=8000, web_dir=tmp_path / "none", web=True, default_web=web)
    assert bare.web_dir is None and "MFACTORY_API_WEB_DIR" not in bare.env
    assert [n.split(" (")[0].split(",")[0] for n in bare.notes] == ["The web page is not built", "Listening on 0.0.0.0"]
