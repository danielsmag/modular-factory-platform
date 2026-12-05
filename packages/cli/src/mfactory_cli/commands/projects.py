"""``mfactory projects list|validate``: the GitHub repositories the home repository follows."""

import json
from collections.abc import Sequence

import click

from mfactory_cli.context import EXIT_PROBLEMS, Context, pass_context
from mfactory_core.home import load_platform_settings
from mfactory_core.projects import FOLDER, ProjectSet, Subscription, load_projects


@click.group("projects")
def projects() -> None:
    """List and check the projects the home repository follows (YAML or Python, in projects/)."""


def _warn_problems(context: Context, found: ProjectSet) -> None:
    if not found.problems:
        return
    context.warn(f"{len(found.problems)} problem(s):")
    for problem in found.problems:
        context.warn(f"  {problem}")


def _lower(values: Sequence[str]) -> set[str]:
    return {value.lower() for value in values}  # GitHub names ignore case


def _matches(
    subscription: Subscription, tags: Sequence[str], orgs: Sequence[str], teams: Sequence[str], owners: Sequence[str]
) -> bool:
    """Every kind of filter given must match; within one kind, any value may (``--tag a --tag b`` is a or b)."""
    wanted: list[tuple[Sequence[str], Sequence[str]]] = [
        (tags, subscription.tags),
        (orgs, (subscription.org,)),
        (teams, subscription.teams),
        (owners, subscription.owners),
    ]
    return all(not given or _lower(given) & _lower(have) for given, have in wanted)


@projects.command("list")
@click.option("--tag", "tags", multiple=True, help="Only projects with this tag. Repeat for any of several.")
@click.option("--org", "orgs", multiple=True, help="Only projects in this org.")
@click.option("--team", "teams", multiple=True, help="Only projects of this team (org/team-slug).")
@click.option("--owner", "owners", multiple=True, help="Only projects this GitHub user owns.")
@click.option("--json", "as_json", is_flag=True, help="Print JSON.")
@pass_context
def list_projects(
    context: Context,
    tags: tuple[str, ...],
    orgs: tuple[str, ...],
    teams: tuple[str, ...],
    owners: tuple[str, ...],
    as_json: bool,
) -> None:
    """Every project, its repository, and its tags, teams and owners."""
    home = context.home()
    found: ProjectSet = load_projects(home)
    shown: list[Subscription] = [s for s in found.subscriptions.values() if _matches(s, tags, orgs, teams, owners)]
    if as_json:
        rows = [
            {
                "name": s.name,
                "repo": s.repo,
                "org": s.org,
                "url": s.url,
                "file": s.file,
                "description": s.description,
                "branch": s.branch,
                "tags": list(s.tags),
                "teams": list(s.teams),
                "owners": list(s.owners),
            }
            for s in shown
        ]
        context.say(json.dumps({"projects": rows, "problems": list(found.problems)}, indent=2, ensure_ascii=False))
        return
    if not shown:
        context.say("No projects match." if found.subscriptions else f"No projects yet: add them to {home / FOLDER}/.")
    else:
        table: list[tuple[str, ...]] = [("NAME", "REPO", "TAGS", "TEAMS", "OWNERS")]
        for s in shown:
            table.append((s.name, s.repo, ",".join(s.tags) or "-", ",".join(s.teams) or "-", ",".join(s.owners) or "-"))
        widths: list[int] = [max(len(row[i]) for row in table) for i in range(len(table[0]))]
        for row in table:
            context.say("  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip())
    _warn_problems(context, found)


@projects.command("validate")
@click.pass_context
def validate(ctx: click.Context) -> None:
    """Check platform.toml and every subscription file. Exits 1 when any has a problem, so CI can run it."""
    context: Context = ctx.find_object(Context)  # type: ignore[assignment]
    home = context.home()
    load_platform_settings(home, context.env)  # a bad setting is an error naming the key
    found: ProjectSet = load_projects(home)
    if not found.files:
        context.say(f"No subscription files in {FOLDER}/.")
    for file in found.files:
        broken: bool = bool(file.errors) or any(p.startswith(f"{file.path}:") for p in found.problems)
        names: str = ", ".join(file.projects) or "-"
        context.say(f"  {'error' if broken else 'ok':<5}  {file.path} ({file.format}): {names}")
    context.say(f"{len(found.subscriptions)} project(s), {len(found.problems)} problem(s).")
    _warn_problems(context, found)
    if found.problems:
        ctx.exit(EXIT_PROBLEMS)
