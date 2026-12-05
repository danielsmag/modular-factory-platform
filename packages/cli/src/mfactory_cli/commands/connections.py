"""``mfactory connections``: list, add, delete and test connections, in the stores platform.toml names."""

import json

import click

from mfactory_cli.context import Context, pass_context
from mfactory_connections import (
    CONNECTION_TYPES,
    Connection,
    Connections,
    ConnectionsError,
    build_connections,
    describe_types,
    generate_key,
)
from mfactory_connections.stores.postgres import URL_ENV
from mfactory_core.db import DatabaseSchema
from mfactory_core.home import load_platform_settings


def _service(context: Context) -> Connections:
    return build_connections(load_platform_settings(context.home(), context.env).connections, context.env)


@click.group("connections")
def connections() -> None:
    """Credentials the platform uses (GitHub, Jira, Slack, Claude API, HTTP), kept encrypted or in a secrets manager."""


@connections.command("types")
@pass_context
def types(context: Context) -> None:
    """Every connection type and its fields."""
    for kind in describe_types():
        context.say(f"{kind['conn_type']:<10} {kind['label']}")
        for f in kind["fields"]:
            marks: str = ", ".join(m for m, on in (("required", f["required"]), ("secret", f["secret"])) if on)
            context.say(f"    {f['name']:<10} {f['label']}" + (f" ({marks})" if marks else ""))


@connections.command("list")
@pass_context
def list_connections(context: Context) -> None:
    """Every connection, its type, and the store it comes from. Secrets are never shown."""
    service: Connections = _service(context)
    found = service.list()
    if not found:
        context.say(
            f"No connections. Add one with `mfactory connections add ID --type TYPE` (stored in {service.default})."
        )
        return
    rows: list[tuple[str, ...]] = [("ID", "TYPE", "STORE", "DESCRIPTION")]
    rows += [
        (item.connection.conn_id, item.connection.conn_type, item.store, item.connection.description) for item in found
    ]
    widths: list[int] = [max(len(row[i]) for row in rows) for i in range(4)]
    for row in rows:
        context.say("  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip())


@connections.command("get")
@click.argument("conn_id")
@pass_context
def get(context: Context, conn_id: str) -> None:
    """One connection as JSON, with its secrets masked."""
    found = _service(context).find(conn_id)
    if found is None:
        raise ConnectionsError(f'no connection "{conn_id}"')
    context.say(json.dumps(found.connection.public() | {"store": found.store}, indent=2))


@connections.command("add")
@click.argument("conn_id")
@click.option(
    "--type", "conn_type", required=True, type=click.Choice(sorted(CONNECTION_TYPES)), help="The connection type."
)
@click.option(
    "--set",
    "pairs",
    multiple=True,
    metavar="FIELD=VALUE",
    help="A field value. Secret fields left out are asked for, hidden.",
)
@click.option("--description", default="", help="What it is for.")
@click.option("--store", default=None, help="Where to save it. Default: [connections] default in platform.toml.")
@click.option("--replace", is_flag=True, help="Replace a connection with this id in that store.")
@pass_context
def add(
    context: Context,
    conn_id: str,
    conn_type: str,
    pairs: tuple[str, ...],
    description: str,
    store: str | None,
    replace: bool,
) -> None:
    """Add a connection. Secret values are asked for with hidden input, so they stay out of the shell's history."""
    kind: type[Connection] = CONNECTION_TYPES[conn_type]
    values: dict[str, str] = {}
    for pair in pairs:
        name, sep, value = pair.partition("=")
        if not sep:
            raise click.BadParameter(f"{pair!r} is not FIELD=VALUE", param_hint="--set")
        values[name] = value
    for field in kind.fields:
        if field.name not in values and (field.required or field.secret):
            values[field.name] = click.prompt(
                field.label,
                hide_input=field.secret,
                default=field.default or ("" if not field.required else None),
                show_default=bool(field.default),
            )
    service: Connections = _service(context)
    target: str = store or service.default
    existing = service.find(conn_id)
    if existing is not None and existing.store == target and not replace:
        raise ConnectionsError(f'"{conn_id}" is already in {target}. Pass --replace to replace it')
    saved: str = service.save(kind(conn_id, values, description=description), target)
    context.say(f"Saved {conn_id} ({conn_type}) in {saved}.")
    if existing is not None and existing.store != saved:
        context.warn(f"Note: {existing.store} also has {conn_id} and is looked up first, so the app uses that one.")


@connections.command("delete")
@click.argument("conn_id")
@click.option("--store", default=None, help="Delete from this store. Default: the first writable store that has it.")
@pass_context
def delete(context: Context, conn_id: str, store: str | None) -> None:
    """Delete a connection."""
    context.say(f"Deleted {conn_id} from {_service(context).delete(conn_id, store)}.")


@connections.command("test")
@click.argument("conn_id")
@click.pass_context
def test(ctx: click.Context, conn_id: str) -> None:
    """Check that a connection's credentials work. Exits 1 when they do not."""
    context: Context = ctx.find_object(Context)  # type: ignore[assignment]
    result = _service(context).test(conn_id)
    context.say(f"{'ok' if result.ok else 'failed'}: {result.message}")
    if not result.ok:
        ctx.exit(1)


@connections.command("migrate")
@pass_context
def migrate(context: Context) -> None:
    """Apply the PostgreSQL schema (Alembic) for saved connections."""
    url: str | None = context.env.get(URL_ENV)
    if not url:
        raise ConnectionsError(f"the postgres store needs {URL_ENV}, as postgresql://user:password@host:5432/db")
    DatabaseSchema(url).upgrade()
    context.say("PostgreSQL schema is current.")


@connections.command("generate-key")
@pass_context
def generate(context: Context) -> None:
    """Print a new Fernet key for MFACTORY_FERNET_KEY."""
    context.say(generate_key())
