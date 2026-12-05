"""``python -m mfactory_cli`` and the ``mfactory`` command, built with Click."""

import os
from collections.abc import Mapping, Sequence
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import click

from mfactory_cli.commands.connections import connections
from mfactory_cli.commands.home import home
from mfactory_cli.commands.init import init
from mfactory_cli.commands.pipes import pipes
from mfactory_cli.commands.projects import projects
from mfactory_cli.commands.settings import settings
from mfactory_cli.commands.start import start
from mfactory_cli.context import Context, FactoryGroup
from mfactory_core.config import find_repo

PACKAGE = "mfactory-cli"
UNKNOWN = "0.0.0"


def package_version() -> str:
    try:
        return version(PACKAGE)
    except PackageNotFoundError:
        return UNKNOWN


@click.group(cls=FactoryGroup, invoke_without_command=True, context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(package_version(), "--version", prog_name="mfactory", message="%(prog)s %(version)s")
@click.option(
    "-C",
    "--repo",
    type=click.Path(file_okay=False, path_type=Path),
    help="The project folder. Default: the nearest folder upward with factory/factory.toml or .git.",
)
@click.pass_context
def cli(ctx: click.Context, repo: Path | None) -> None:
    """The modular-factory platform command line."""
    # A caller (a test) may pass the environment as ``obj``; otherwise it is the process's.
    env: Mapping[str, str] = ctx.obj if isinstance(ctx.obj, Mapping) else os.environ
    start: Path = (repo or Path.cwd()).resolve()
    ctx.obj = Context(repo=(repo or find_repo(Path.cwd())).resolve(), env=env, start=start)
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


cli.add_command(connections)
cli.add_command(home)
cli.add_command(init)
cli.add_command(pipes)
cli.add_command(projects)
cli.add_command(settings)
cli.add_command(start)


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command and return its exit code (``ctx.exit(n)`` in a command gives ``n``)."""
    try:
        result: object = cli.main(
            args=list(argv) if argv is not None else None, prog_name="mfactory", standalone_mode=False
        )
    except click.ClickException as e:
        e.show()
        return e.exit_code
    except click.Abort:
        click.echo("Aborted.", err=True)
        return 1
    # Click returns the code of ``ctx.exit(n)``, ``--help`` and ``--version``; a command that returns returns None.
    return result if isinstance(result, int) else 0


if __name__ == "__main__":
    raise SystemExit(main())
