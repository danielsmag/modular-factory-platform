"""``mfactory-cli skills``: which folders the kit goes to, what is asked, and what the user is told."""

import sys
from collections.abc import Collection, Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Final

import typer

from mfactory_cli.platform import DEFAULT_URL, UNRELEASED, URL_ENV
from mfactory_core.errors import FactoryError
from mfactory_core.home import HomeError, find_home
from mfactory_core.skill_kit import SkillError, SkillFile, SkillKit


class Tool(StrEnum):
    CLAUDE = "claude"
    CURSOR = "cursor"
    CODEX = "codex"


FOLDERS: Final[Mapping[Tool, str]] = {
    Tool.CLAUDE: ".claude/skills",
    Tool.CURSOR: ".cursor/skills",
    Tool.CODEX: ".agents/skills",
}
"""Where each tool looks, in a repository and in the user's own folder alike."""
ALL: Final = "all"


def targets(root: Path, tools: Collection[Tool]) -> list[Path]:
    """The folders of skills under ``root`` for ``tools``. Two that are one by a link are one.

    Cursor reads Claude Code's folder too, so with both chosen it gets none of its own: it would list each skill twice.
    """
    chosen: list[Tool] = [t for t in Tool if t in tools and not (t is Tool.CURSOR and Tool.CLAUDE in tools)]
    return _distinct([root / FOLDERS[tool] for tool in chosen])


def _distinct(folders: Sequence[Path]) -> list[Path]:
    return list({folder.resolve(): folder for folder in folders}.values())


def ask_tools() -> list[Tool]:
    """Ask which coding tools the user has. Several are given with commas."""
    _must_be_a_terminal("--tool claude, --tool cursor or --tool codex")
    names: str = ", ".join(Tool)
    while True:
        answer: str = typer.prompt(f"Which coding tool do you use? ({names}, or {ALL}; several with commas)")
        given: list[str] = [part.strip().lower() for part in answer.split(",") if part.strip()]
        if given == [ALL]:
            return list(Tool)
        if given and set(given) <= set(Tool):
            return [Tool(name) for name in given]
        print(f"Not one of {names} or {ALL}: {answer}")


def ask_user_level() -> bool:
    """Ask where to install. True: the user's own folder."""
    _must_be_a_terminal("--user or --home")
    print("Where should the skills go?")
    print("  user  your own folder: only for you, in every repository")
    print("  home  the home repository: commit them, and your team has them there")
    while True:
        answer: str = typer.prompt("user or home", default="user").strip().lower()
        if answer in ("user", "home"):
            return answer == "user"


def _must_be_a_terminal(flags: str) -> None:
    """A script or CI gets an error that names the flags, not a question nobody answers."""
    if not sys.stdin.isatty():
        raise SkillError(f"say {flags}: there is no terminal to ask in")


def _show(target: Path, results: Sequence[SkillFile]) -> bool:
    """Print what was done in ``target``. Returns whether a file was kept because the user changed it."""
    print(target)
    for file in results:
        print(f"  {'changed by you, kept' if file.result == 'kept' else file.result:<20}  {file.path}")
    return any(file.result == "kept" for file in results)


def _end(kept: bool) -> int:
    if kept:
        print("Some files were not updated, because you changed them. --force replaces them.", file=sys.stderr)
    return 1 if kept else 0


def _connect(tool: Tool, url: str) -> str:
    """How to give ``tool`` the platform's MCP server. The user puts the token in: the CLI never holds it."""
    if tool is Tool.CLAUDE:
        return (
            f"  Claude Code:  claude mcp add --scope user --transport http mfactory {url} "
            '--header "Authorization: Bearer <your token>"'
        )
    if tool is Tool.CODEX:
        return (
            f"  Codex:        codex mcp add mfactory --url {url} --bearer-token-env-var MFACTORY_TOKEN\n"
            "                and export MFACTORY_TOKEN in the shell that starts Codex"
        )
    return (
        '  Cursor:       in ~/.cursor/mcp.json, under "mcpServers":\n'
        f'                "mfactory": {{"url": "{url}", "headers": {{"Authorization": "Bearer <your token>"}}}}'
    )


def install(kit: SkillKit, root: Path, tools: Collection[Tool], force: bool, env: Mapping[str, str]) -> int:
    folders: list[Path] = targets(root, tools)
    if not force:
        blocked: list[str] = [str(folder / path) for folder in folders for path in kit.conflicts(folder)]
        if blocked:  # asked of every folder first, so an install is not left half done
            raise SkillError(f"no install wrote these files: {', '.join(blocked)}. --force replaces them")
    kept: list[bool] = [_show(folder, kit.install(folder, force=force)) for folder in folders]
    url: str = env.get(URL_ENV, DEFAULT_URL).rstrip("/") + "/mcp"
    print("\nThe skills use the platform's MCP server.")
    print("Add it, with a token of yours (on the page: Settings, Account):\n")
    print("\n".join(_connect(tool, url) for tool in Tool if tool in tools))
    return _end(any(kept))


def _installed(kit: SkillKit, roots: Sequence[Path], tools: Collection[Tool]) -> list[Path]:
    """The folders under ``roots`` that have a kit."""
    folders: list[Path] = _distinct([root / FOLDERS[tool] for root in roots for tool in Tool if tool in tools])
    return [folder for folder in folders if kit.installed_version(folder) is not None]


def roots(user: bool | None, start: Path, env: Mapping[str, str]) -> list[Path]:
    """Where skills may be: the user's own folder, the home repository, or, when ``user`` is None, both."""
    if user is not None:
        return [Path.home() if user else find_home(start, env)]
    try:
        return [Path.home(), find_home(start, env)]
    except HomeError:  # one who only uses the platform has no home repository
        return [Path.home()]


def update(kit: SkillKit, places: Sequence[Path], tools: Collection[Tool], force: bool) -> int:
    folders: list[Path] = _installed(kit, places, tools)
    if not folders:
        named: str = " or ".join(map(str, places))
        raise SkillError(f"no skills are installed in {named}. Run `mfactory-cli skills install`")
    kept: list[bool] = [_show(folder, kit.update(folder, force=force)) for folder in folders]
    return _end(any(kept))


def old_kit_warning(kit: SkillKit, places: Sequence[Path], cli: str) -> str | None:
    """A sentence when installed skills are from another release than this CLI, else None. Never an error: it is said in
    passing."""
    try:
        for folder in _installed(kit, places, list(Tool)):
            found: str = kit.installed_version(folder) or ""
            if found != cli and not {found, cli} & UNRELEASED:
                return f"the skills in {folder} are from {found}, this CLI is {cli}. Run `mfactory-cli skills update`"
    except FactoryError as e:
        return str(e)
    return None
