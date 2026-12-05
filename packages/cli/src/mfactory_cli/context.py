"""What every command gets: the project root and the environment, plus how to write."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import click

from mfactory_core.config import LoadedSettings, load_settings
from mfactory_core.errors import FactoryError
from mfactory_core.home import find_home

EXIT_OK = 0
EXIT_PROBLEMS = 1  # the command ran and found problems, such as a broken pipe file
EXIT_ERROR = 2  # the command could not run: a bad setting, an unknown pipe


@dataclass(frozen=True, slots=True)
class Context:
    """Built once by the ``mfactory`` group and handed to every command as Click's ``obj``."""

    repo: Path
    env: Mapping[str, str]
    start: Path | None = None
    """Where commands look upward from for the home repository: ``-C``, else the current folder."""

    def settings(self) -> LoadedSettings:
        return load_settings(self.repo, self.env)

    def home(self) -> Path:
        """The home repository: ``MFACTORY_HOME``, else the nearest folder upward with ``platform.toml``."""
        return find_home(self.start or self.repo, self.env)

    @staticmethod
    def say(text: str = "", *, newline: bool = True) -> None:
        click.echo(text, nl=newline)

    @staticmethod
    def warn(text: str) -> None:
        click.echo(text, err=True)


pass_context = click.make_pass_decorator(Context)


class FactoryCommandError(click.ClickException):
    """A core error, shown as ``Error: <message>`` with no traceback."""

    exit_code = EXIT_ERROR


class FactoryGroup(click.Group):
    """A group that turns core's errors into clean messages for every command under it."""

    def invoke(self, ctx: click.Context) -> object:
        try:
            return super().invoke(ctx)
        except FactoryError as e:
            raise FactoryCommandError(str(e)) from e
