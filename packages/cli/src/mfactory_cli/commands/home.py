"""``mfactory home init``: write a home repository, where the platform is managed (like AIRFLOW_HOME)."""

from pathlib import Path

import click

from mfactory_cli.context import Context, pass_context
from mfactory_core.home import HOME_ENV, HOME_FILE, init_home


@click.group("home")
def home() -> None:
    """The home repository: platform.toml and the projects it follows."""


@home.command("init")
@click.argument("path", required=False, type=click.Path(file_okay=False, path_type=Path))
@pass_context
def init(context: Context, path: Path | None) -> None:
    """Write a home repository in PATH (default: MFACTORY_HOME, else this folder).

    Writes platform.toml, projects/ with an example in YAML and one in Python, .gitignore, and
    docker-compose.yml with its secrets in .env (git-ignored), to run the platform in Docker.
    Never overwrites a file: run it again to put back only what is missing.
    """
    named: str | None = context.env.get(HOME_ENV)
    target: Path = (path or (Path(named).expanduser() if named else context.start or Path.cwd())).resolve()
    results = init_home(target)
    context.say(f"Home: {target}")
    for result in results:
        context.say(f"  {'created' if result.created else 'kept   '}  {result.path}")
    if not any(result.created for result in results):
        context.say("Everything was already there; nothing changed.")
    context.say()
    context.say("Next:")
    context.say("  add the repositories to follow in projects/ (YAML or Python), then run `mfactory projects list`")
    context.say(f"  commands find this home from inside it, or with {HOME_ENV}={target}")
    context.say(
        "  run the platform: `mfactory start`, or in Docker: `docker compose up -d`, then http://127.0.0.1:4747"
    )
    context.say(f"  keep it in git; secrets go in .env (git-ignored), never in {HOME_FILE}")
