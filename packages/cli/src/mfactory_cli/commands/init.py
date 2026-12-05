"""``mfactory init``: write the factory's folders and starter files into a project."""

import click

from mfactory_cli.context import Context, pass_context
from mfactory_core.config import SETTINGS_FILE
from mfactory_core.home import release_wheel
from mfactory_core.project import init_project


@click.command("init")
@pass_context
def init(context: Context) -> None:
    """Set up the factory in this project.

    Writes factory/factory.toml, the pipes folder and the starter files. Never overwrites a file:
    run it again to put back only what is missing.
    """
    results = init_project(context.repo)
    context.say(f"Project: {context.repo}")
    for result in results:
        context.say(f"  {'created' if result.created else 'kept   '}  {result.path}")
    if not any(result.created for result in results):
        context.say("Everything was already there; nothing changed.")
    context.say()
    context.say("Next:")
    context.say(f"  edit {SETTINGS_FILE}, or run `mfactory settings` to see every setting")
    context.say("  add pipes to factory/pipes/ (YAML or Python), then run `mfactory pipes list`")
    context.say("  for type checks and tests of Python pipes (mfactory.sdk.testing), install the SDK:")
    context.say(f'    pip install "mfactory-sdk @ {release_wheel("mfactory-sdk")}"')
