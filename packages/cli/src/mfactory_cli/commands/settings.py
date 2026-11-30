"""``mfactory settings [show|get|set]``: the project's settings and where each value comes from."""

import click

from mfactory_cli.context import Context, pass_context
from mfactory_core.config import LOCAL_SETTINGS_FILE, set_setting, setting_specs, toml_literal


@click.group("settings", invoke_without_command=True)
@click.pass_context
def settings(ctx: click.Context) -> None:
    """Show or change settings. With no command, shows them.

    Settings come from the defaults, then factory/factory.toml, then factory/factory.local.toml,
    then environment variables MFACTORY_<SECTION>_<KEY>. Each one overrides the one before.
    """
    if ctx.invoked_subcommand is None:
        ctx.invoke(show)


@settings.command("show")
@pass_context
def show(context: Context) -> None:
    """Every setting, its value, and where the value comes from."""
    loaded = context.settings()
    rows: list[tuple[str, str, str]] = [("SETTING", "VALUE", "FROM")]
    for spec in setting_specs():
        rows.append((spec.name, toml_literal(loaded.value(spec.name)), loaded.sources[spec.name]))
    widths: list[int] = [max(len(row[i]) for row in rows) for i in range(3)]
    for row in rows:
        context.say("  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip())


@settings.command("get")
@click.argument("name")
@pass_context
def get(context: Context, name: str) -> None:
    """One setting's value. NAME is section.key, such as pipes.folder."""
    value = context.settings().value(name)
    context.say(str(value).lower() if isinstance(value, bool) else str(value))


@settings.command("set")
@click.argument("name")
@click.argument("value")
@click.option("--local", is_flag=True, help=f"Write to {LOCAL_SETTINGS_FILE} instead (not committed).")
@pass_context
def set_(context: Context, name: str, value: str, local: bool) -> None:
    """Change one setting in factory/factory.toml, keeping the rest of the file as it is."""
    path = set_setting(context.repo, name, value, local=local)
    written: str = path.relative_to(context.repo).as_posix()
    loaded = context.settings()
    context.say(f"{name} = {toml_literal(loaded.value(name))} in {written}")
    if loaded.sources[name] != written:
        context.warn(f"note: {loaded.sources[name]} overrides it, so the value in effect is still from there")
