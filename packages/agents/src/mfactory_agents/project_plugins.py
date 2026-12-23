"""The plugins a project keeps in its own repository: folders of skills, hooks and rules.

Every plugin in the repository is used: each folder with a ``.claude-plugin/plugin.json`` or
``.cursor-plugin/plugin.json``, and each folder a ``marketplace.json`` in the repository lists. Two things narrow that:

- ``enabledPlugins`` of ``.claude/settings.json`` turns one off with ``"<name>@<marketplace>": false``
  (``<name>@skills-dir`` for a plugin folder in ``.claude/skills/``);
- a pipe's step names the folders to use in ``plugins``: only those, whatever the settings say, and none for ``[]``.

A plugin that has to be downloaded is not used: the trace says so. Of a plugin's parts, its commands, agents and MCP
servers are not used.
"""

import json
import posixpath
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final

from mfactory_core.errors import FactoryError

SETTINGS_FILE: Final = ".claude/settings.json"
_CLAUDE_MANIFEST: Final = ".claude-plugin/plugin.json"
_CURSOR_MANIFEST: Final = ".cursor-plugin/plugin.json"
_MANIFESTS: Final = (_CLAUDE_MANIFEST, _CURSOR_MANIFEST)
_MARKETPLACES: Final = (".claude-plugin/marketplace.json", ".cursor-plugin/marketplace.json")
_SKILLS_FOLDER: Final = ".claude/skills/"
_UNUSED: Final = ("commands", "agents", ".mcp.json", "mcp.json")

type ReadFile = Callable[[str], bytes]


@dataclass(frozen=True, slots=True)
class PluginHooks:
    """A plugin's hooks as a settings file would hold them, and where they are written."""

    file: str
    content: bytes


@dataclass(frozen=True, slots=True)
class Plugin:
    name: str
    root: str
    """Its folder, from the repository's root."""
    is_cursor: bool
    skills: tuple[str, ...] = ()
    """Its ``SKILL.md`` files."""
    rules: tuple[str, ...] = ()
    hooks: tuple[PluginHooks, ...] = ()


@dataclass(frozen=True, slots=True)
class ProjectPlugins:
    plugins: tuple[Plugin, ...] = ()
    folders: tuple[str, ...] = ()
    """Every plugin folder in ``.claude/skills/``, used or not: what is in one is not a skill of the project's."""
    problems: tuple[str, ...] = ()


class _Repository:
    """The repository's files, and what went wrong while reading them."""

    def __init__(self, paths: Iterable[str], read: ReadFile) -> None:
        self.paths: list[str] = sorted(paths)
        self.names: frozenset[str] = frozenset(self.paths)
        self.problems: list[str] = []
        self._read = read

    def read(self, path: str) -> bytes | None:
        try:
            return self._read(path)
        except FactoryError as e:
            self.problems.append(f"{path} cannot be read: {e}")
            return None

    def json(self, path: str) -> dict[str, Any]:
        """The object in a JSON file. Empty when there is none, and a problem when it is damaged."""
        content: bytes | None = self.read(path) if path in self.names else None
        if content is None:
            return {}
        try:
            data: object = json.loads(content)
        except ValueError as e:
            self.problems.append(f"{path} is not JSON: {e}")
            return {}
        return data if isinstance(data, dict) else {}

    def under(self, folder: str) -> list[str]:
        return [path for path in self.paths if folder == "." or path.startswith(f"{folder}/")]


def find_plugins(paths: Iterable[str], read: ReadFile, only: Collection[str] | None = None) -> ProjectPlugins:
    """The plugins in the repository that are not turned off. ``only`` names the folders to use instead."""
    repo = _Repository(paths, read)
    settings: dict[str, Any] = repo.json(SETTINGS_FILE)
    switches: Mapping[str, Any] = _mapping(settings.get("enabledPlugins"))
    folders: list[str] = [root for path in repo.paths if (root := _root_of(path, _MANIFESTS))]
    in_skills: tuple[str, ...] = tuple(root for root in folders if root.startswith(_SKILLS_FOLDER))
    listed: dict[str, _Listed] = _from_marketplaces(repo)
    wanted: list[str]
    if only is None:
        off: set[str] = {root for root, entry in listed.items() if switches.get(entry.key) is False}
        for root in in_skills:
            name: str = str(repo.json(f"{root}/{_CLAUDE_MANIFEST}").get("name") or posixpath.basename(root))
            if switches.get(f"{name}@skills-dir") is False:
                off.add(root)
        wanted = [root for root in dict.fromkeys([*listed, *folders]) if root not in off]
        here: set[str] = {entry.key for entry in listed.values()}
        repo.problems += [
            f"the plugin {key} is not in the repository, so it is not used"
            for key, value in switches.items()
            if value is True and key not in here and not key.endswith("@skills-dir")
        ]
    else:
        wanted = []
        for folder in only:
            found: str | None = _inside(".", folder)
            if found is None or not repo.under(found):
                repo.problems.append(f'the step names the plugin "{folder}", and the repository has no such folder')
            else:
                wanted.append(found)
    quiet: bool = settings.get("disableAllHooks") is True
    plugins: list[Plugin] = [
        _plugin(repo, root, listed[root].entry if root in listed else {}, quiet=quiet) for root in dict.fromkeys(wanted)
    ]
    return ProjectPlugins(tuple(plugins), in_skills, tuple(dict.fromkeys(repo.problems)))


@dataclass(frozen=True, slots=True)
class _Listed:
    """A plugin as a marketplace of the repository lists it."""

    key: str
    """``<name>@<marketplace>``, as settings name it."""
    entry: Mapping[str, Any]


def _root_of(path: str, endings: Iterable[str]) -> str | None:
    """The folder ``path`` makes a plugin or a marketplace, when it is one of ``endings`` in it."""
    if "node_modules" in path.split("/"):  # a dependency's, not the project's
        return None
    for ending in endings:
        if path == ending:
            return "."
        if path.endswith(f"/{ending}"):
            return path.removesuffix(f"/{ending}")
    return None


def _from_marketplaces(repo: _Repository) -> dict[str, _Listed]:
    """The folders of the repository that its marketplaces list as plugins."""
    found: dict[str, _Listed] = {}
    for path in repo.paths:
        base: str | None = _root_of(path, _MARKETPLACES)
        if base is None:
            continue
        market: dict[str, Any] = repo.json(path)
        prefix: object = _mapping(market.get("metadata")).get("pluginRoot")
        entries: object = market.get("plugins")
        for entry in entries if isinstance(entries, list) else []:
            source: object = entry.get("source") if isinstance(entry, dict) else None
            if isinstance(source, dict) and "source" not in source:  # Cursor's way to write a folder
                source = source.get("path")
            if not isinstance(source, str):  # one to download
                continue
            bare: bool = not source.startswith(".")
            root: str | None = _inside(
                base, posixpath.join(prefix, source) if bare and isinstance(prefix, str) else source
            )
            if root is not None and repo.under(root):
                found.setdefault(root, _Listed(f"{entry.get('name')}@{market.get('name')}", entry))
    return found


def _plugin(repo: _Repository, root: str, entry: Mapping[str, Any], *, quiet: bool) -> Plugin:
    """Read the plugin in ``root``. ``entry`` is its marketplace's, which is the manifest of one that has none."""
    claude, cursor = posixpath.normpath(f"{root}/{_CLAUDE_MANIFEST}"), posixpath.normpath(f"{root}/{_CURSOR_MANIFEST}")
    is_cursor: bool = cursor in repo.names and claude not in repo.names
    has_manifest: bool = is_cursor or claude in repo.names
    manifest: Mapping[str, Any] = repo.json(cursor if is_cursor else claude) if has_manifest else entry
    name: str = str(manifest.get("name") or entry.get("name") or posixpath.basename(root))
    files: list[str] = repo.under(root)

    def listed(part: str, *, adds: bool) -> list[str]:
        """The part's folders: the usual one, and the manifest's beside it or in its place."""
        own: list[str] = [p for p in map(lambda v: _inside(root, v), _strings(manifest.get(part))) if p]
        return own if own and not adds else [posixpath.normpath(f"{root}/{part}"), *own]

    folders: list[str] = listed("skills", adds=not is_cursor)
    if has_manifest and entry:
        folders += [p for value in _strings(entry.get("skills")) if (p := _inside(root, value))]
        if entry.get("hooks"):
            repo.problems.append(f"the plugin {name}: the hooks in its marketplace's entry are not used")
    single: str = posixpath.normpath(f"{root}/SKILL.md")
    skills: list[str] = [
        path for path in files if path.endswith("/SKILL.md") and any(path.startswith(f"{f}/") for f in folders)
    ]
    if not skills and single in repo.names:
        skills = [single]
    rules: list[str] = []
    if is_cursor:
        kept: list[str] = listed("rules", adds=False)
        rules = [p for p in files if p.endswith((".md", ".mdc")) and any(p == f or p.startswith(f"{f}/") for f in kept)]
    unused: list[str] = [
        part
        for part in _UNUSED
        if (at := posixpath.normpath(f"{root}/{part}")) in repo.names or any(p.startswith(f"{at}/") for p in files)
    ]
    if unused:
        repo.problems.append(f"the plugin {name}: its {', '.join(unused)} are not supported, so they are not used")
    hooks: tuple[PluginHooks, ...] = ()
    if is_cursor or not quiet:
        hooks = _plugin_hooks(repo, root, manifest.get("hooks"), replaces=is_cursor)
    return Plugin(name, root, is_cursor, tuple(skills), tuple(rules), hooks)


def _plugin_hooks(repo: _Repository, root: str, declared: object, *, replaces: bool) -> tuple[PluginHooks, ...]:
    """The hooks in the usual file and in what the manifest declares: files, or the hooks themselves."""
    usual: str = posixpath.normpath(f"{root}/hooks/hooks.json")
    files: list[str] = [p for value in _strings(declared) if (p := _inside(root, value))]
    if not (declared and replaces):
        files.insert(0, usual)
    found: list[PluginHooks] = []
    for file in dict.fromkeys(files):
        content: bytes | None = repo.read(file) if file in repo.names else None
        if content is not None:
            found.append(PluginHooks(file, content))
        elif file != usual:
            repo.problems.append(f"{file} is named as a plugin's hooks, and is not there")
    for inline in declared if isinstance(declared, list) else [declared]:
        if isinstance(inline, dict):
            events: object = inline["hooks"] if isinstance(inline.get("hooks"), dict) else inline
            found.append(PluginHooks(f"{root}'s plugin.json", json.dumps({"hooks": events}).encode()))
    return tuple(found)


def _inside(base: str, path: str) -> str | None:
    """``path`` from ``base``, or None when it leaves the repository."""
    joined: str = posixpath.normpath(posixpath.join(base, path))
    return None if joined.startswith(("/", "../")) or joined == ".." else joined


def _strings(value: object) -> list[str]:
    items: list[object] = value if isinstance(value, list) else [value]
    return [item for item in items if isinstance(item, str)]


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, dict) else {}
