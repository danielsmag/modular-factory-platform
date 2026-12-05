"""``mfactory start``: the whole platform in one process and one port, as ``airflow standalone``.

Run it in the home repository. It serves the API and the built web page together, at the host and
port in ``platform.toml`` ``[server]`` (or ``MFACTORY__SERVER__PORT``, or ``--port``). The server's
packages load only here, so the other commands stay light.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import click

from mfactory_cli.context import Context, pass_context
from mfactory_core.home import load_platform_settings
from mfactory_core.projects import load_projects
from mfactory_core.settings import LOCAL_HOSTS


@dataclass(frozen=True, slots=True)
class StartPlan:
    home: Path
    host: str
    port: int
    web_dir: Path | None
    """None: the API only, because the page is not built or ``--no-web`` was given."""
    env: dict[str, str]
    """What the API is built from: the caller's environment plus the home, host, port and page."""
    notes: list[str] = field(default_factory=list)

    @property
    def url(self) -> str:
        shown: str = "127.0.0.1" if self.host in ("0.0.0.0", "::") else self.host  # noqa: S104 - only for display
        return f"http://{shown}:{self.port}"


def plan_start(
    home: Path,
    env: Mapping[str, str],
    *,
    host: str | None,
    port: int | None,
    web_dir: Path | None,
    web: bool,
    default_web: Path,
) -> StartPlan:
    """What ``start`` will run. Settings come from ``platform.toml`` and its variables; the flags win."""
    server = load_platform_settings(home, env).server
    chosen_host: str = host or server.host
    chosen_port: int = port or server.port
    notes: list[str] = []
    folder: Path | None = None
    if web:
        folder = (web_dir or default_web).resolve()
        if not (folder / "index.html").is_file():
            notes.append(
                f"The web page is not built ({folder}): run `cd web && npm install && npm run build`. "
                "Serving the API only."
            )
            folder = None
    if chosen_host not in LOCAL_HOSTS and "MFACTORY_API_ALLOWED_HOSTS" not in env:
        notes.append(
            f"Listening on {chosen_host}, but the API answers only a Host of {', '.join(LOCAL_HOSTS)}. "
            "List the names people will use in MFACTORY_API_ALLOWED_HOSTS."
        )
    server_env: dict[str, str] = dict(env) | {
        "MFACTORY_HOME": str(home),
        "MFACTORY_API_HOST": chosen_host,
        "MFACTORY_API_PORT": str(chosen_port),
    }
    if folder is not None:
        server_env["MFACTORY_API_WEB_DIR"] = str(folder)
    else:
        server_env.pop("MFACTORY_API_WEB_DIR", None)
    return StartPlan(home, chosen_host, chosen_port, folder, server_env, notes)


@click.command("start")
@click.option("--host", default=None, help="Listen on this address. Default: [server] host in platform.toml.")
@click.option("--port", type=int, default=None, help="Listen on this port. Default: [server] port in platform.toml.")
@click.option(
    "--web-dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="A built web page. Default: web/dist.",
)
@click.option("--no-web", is_flag=True, help="Serve the API only.")
@pass_context
def start(context: Context, host: str | None, port: int | None, web_dir: Path | None, no_web: bool) -> None:
    """Start the platform: the API and the web page, in one process, for this home repository."""
    try:
        import uvicorn  # noqa: PLC0415 - the server loads only for this command

        from mfactory_api import build_app  # noqa: PLC0415
        from mfactory_api.web import default_web_dir  # noqa: PLC0415
    except ImportError:
        raise click.ClickException("`start` needs the server: install mfactory-cli[server]") from None
    home: Path = context.home()
    plan: StartPlan = plan_start(
        home, context.env, host=host, port=port, web_dir=web_dir, web=not no_web, default_web=default_web_dir()
    )
    found = load_projects(home)
    context.say(f"modular-factory platform  {plan.url}")
    context.say(f"  home      {home}")
    context.say(
        f"  projects  {len(found.subscriptions)}" + (f", {len(found.problems)} problem(s)" if found.problems else "")
    )
    context.say(f"  web page  {plan.web_dir or 'not served'}")
    context.say(f"  API docs  {plan.url}/api/v1/docs")
    for note in plan.notes:
        context.warn(f"Note: {note}")
    context.say()
    uvicorn.run(build_app(plan.env), host=plan.host, port=plan.port)
