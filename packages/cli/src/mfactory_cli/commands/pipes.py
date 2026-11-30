"""``mfactory pipes list|validate|show``: the project's pipes, from factory/pipes/."""

import json

import click

from mfactory_cli.context import EXIT_PROBLEMS, Context, pass_context
from mfactory_core.config import LoadedSettings
from mfactory_core.pipes import PipeSet, dump_yaml, load_pipes

DIGEST_SHOWN = 12


@click.group("pipes")
def pipes() -> None:
    """List, check and show the project's pipes (YAML or Python, in factory/pipes/)."""


def _load(context: Context) -> tuple[PipeSet, LoadedSettings]:
    settings: LoadedSettings = context.settings()
    pipes_settings = settings.settings.pipes
    found: PipeSet = load_pipes(context.repo, pipes_settings.folder, timeout=pipes_settings.load_timeout_seconds)
    return found, settings


def _warn_problems(context: Context, found: PipeSet) -> None:
    if not found.problems:
        return
    context.warn(f"{len(found.problems)} problem(s):")
    for problem in found.problems:
        context.warn(f"  {problem}")


def _table(context: Context, rows: list[tuple[str, ...]]) -> None:
    widths: list[int] = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    for row in rows:
        context.say("  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip())


@pipes.command("list")
@pass_context
def list_pipes(context: Context) -> None:
    """Every pipe, where it is declared, and its digest."""
    found, settings = _load(context)
    default_name: str = settings.settings.pipes.default
    rows: list[tuple[str, ...]] = [("NAME", "FILE", "EXTENDS", "STEPS", "DIGEST")]
    for name, pipe in found.pipelines.items():
        marker: str = " *" if name == default_name else ""
        rows.append((name + marker, pipe.file, pipe.extends or "-", str(len(pipe.steps)), pipe.digest[:DIGEST_SHOWN]))
    _table(context, rows)
    context.say(f"\n* the default pipe (pipes.default = {default_name!r})")
    _warn_problems(context, found)


@pipes.command("validate")
@click.pass_context
def validate(ctx: click.Context) -> None:
    """Check every pipe file. Exits 1 when any has a problem, so CI can run it."""
    context: Context = ctx.find_object(Context)  # type: ignore[assignment]
    found, settings = _load(context)
    if not found.files:
        context.say(f"No pipe files in {settings.settings.pipes.folder}/; the built-in default pipe is used.")
    for file in found.files:
        broken: bool = bool(file.errors) or any(p.startswith(f"{file.path}:") for p in found.problems)
        names: str = ", ".join(file.pipes) or "-"
        context.say(f"  {'error' if broken else 'ok':<5}  {file.path} ({file.format}): {names}")
    context.say(f"{len(found.pipelines)} pipe(s) ready, {len(found.problems)} problem(s).")
    _warn_problems(context, found)
    if found.problems:
        ctx.exit(EXIT_PROBLEMS)


@pipes.command("show")
@click.argument("name", required=False)
@click.option("--format", "output", type=click.Choice(["yaml", "json"]), default="yaml", show_default=True)
@pass_context
def show(context: Context, name: str | None, output: str) -> None:
    """One pipe, with what it extends merged in. NAME defaults to the pipes.default setting."""
    found, settings = _load(context)
    pipe = found.get(name or settings.settings.pipes.default)
    if output == "json":
        document = {"pipes": {pipe.name: pipe.to_declaration()}, "file": pipe.file, "digest": pipe.digest}
        context.say(json.dumps(document, indent=2, ensure_ascii=False))
    else:
        context.say(f"# {pipe.name}, from {pipe.file}, with what it extends merged in. digest {pipe.digest}")
        context.say(dump_yaml(pipe), newline=False)
    _warn_problems(context, found)
