"""The instructions, skills and rules a project keeps in its own repository, as text for an agent's input.

A project writes them once, for Claude Code, Cursor or a tool like them, and the platform's agents follow the same ones:

- **Skills**: a ``<name>/SKILL.md`` under ``.claude/skills/``, ``.cursor/skills/`` or ``.agents/skills/``, at the root
  or in a folder of the repository, which it is then for. The agent is given each one's name, description and path, and
  reads the file only when its task matches: a repository may have many.
- **Rules**: ``.claude/rules/**/*.md`` (Claude Code) and ``.cursor/rules/**/*.mdc`` (Cursor). A rule for every task is
  given whole. One for some files (``paths``, ``globs``) or some tasks (Cursor's ``description``) is named with them
  instead, for the agent to read when it applies. A Cursor rule with none of these is only for a person to call on.
- **Instructions**, which such tools also call memory: ``AGENTS.md``, ``CLAUDE.md`` and the others in ``_MEMORY``. The
  root's are given whole, before the rules; one in a folder is named as being for that folder.

What a tool remembers outside the repository, or in a file git ignores (``CLAUDE.local.md``), is not here to read.
"""

import json
import posixpath
import re
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final

import yaml

from mfactory_agents.project_plugins import ProjectPlugins
from mfactory_core.errors import FactoryError

MAX_RULES_CHARS: Final = 40_000
"""The most text of instructions and rules put in an input. One that does not fit is named, for the agent to read."""
MAX_DESCRIPTION_CHARS: Final = 1_000
_TOOLS: Final = (".claude", ".cursor", ".agents")
"""The folders skills are kept in. A skill kept in several is listed once, from the first of these."""
_SKILL: Final = re.compile(
    r"^(?:(?P<scope>.+?)/)?(?P<tool>\.claude|\.cursor|\.agents)/skills/(?:.+/)?(?P<name>[^/]+)/SKILL\.md$"
)
_RULE: Final = re.compile(r"^(?:\.claude/rules/.+\.md|\.cursor/rules/.+\.mdc)$")
_MEMORY: Final = (
    "AGENTS.md",
    "CLAUDE.md",
    ".claude/CLAUDE.md",
    "GEMINI.md",
    ".cursorrules",
    ".windsurfrules",
    ".github/copilot-instructions.md",
)
"""The files of standing instructions, at the root of the repository, in the order they are given."""
_FOLDER_MEMORY: Final = re.compile(r"^(?P<folder>.+)/(?:AGENTS|CLAUDE|GEMINI)\.md$")
_BARE_GLOB: Final = re.compile(r"^(\s*(?:(?:globs|paths):|-)[ \t]+)([*{].*?)[ \t]*\r?$", re.MULTILINE)
"""A pattern such as ``globs: **/*.ts``, which Cursor writes without quotes and YAML does not take."""
_FRONT_MATTER: Final = re.compile(r"\A---[ \t]*\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)", re.DOTALL | re.MULTILINE)


@dataclass(frozen=True, slots=True)
class Skill:
    name: str
    description: str
    path: str
    files: tuple[str, ...] = ()
    """The files it is for. Empty: every file."""
    plugin_root: str = ""
    """The folder of the plugin it is part of, if it is."""


@dataclass(frozen=True, slots=True)
class Rule:
    path: str
    text: str
    when: str = ""
    """When to read it, such as before work on some files. Empty: it is for every task."""


@dataclass(frozen=True, slots=True)
class ProjectGuides:
    skills: tuple[Skill, ...] = ()
    rules: tuple[Rule, ...] = ()
    problems: tuple[str, ...] = ()
    """What could not be read or found, a line each. A damaged file never stops a run."""

    def as_text(self) -> str:
        """The sections to add to an agent's input, or nothing when the project has neither."""
        return self._rules_text() + self._skills_text()

    def _rules_text(self) -> str:
        whole: list[str] = []
        named: list[str] = []
        left: int = MAX_RULES_CHARS
        for rule in self.rules:
            if rule.when:
                named.append(f"- `{rule.path}`: read it {rule.when}")
            elif len(rule.text) > left:
                named.append(f"- `{rule.path}`: read it before you start")
            else:
                left -= len(rule.text)
                whole.append(f"### {rule.path}\n\n{rule.text}")
        if not whole and not named:
            return ""
        parts: list[str] = [
            "\n## Project rules\n\nThe repository's own instructions and rules. Follow them. "
            "Where one says `@some/file`, read that file too.",
            *whole,
        ]
        if named:
            parts.append("\n".join(named))
        return "\n\n".join(parts) + "\n"

    def _skills_text(self) -> str:
        if not self.skills:
            return ""
        listed: str = "\n".join(_skill_line(skill) for skill in self.skills)
        return (
            "\n## Project skills\n\nThe repository has instructions for some kinds of work. When one below matches "
            "your task, read its file before you start and follow it. A path inside it is relative to "
            "its own folder.\n\n"
            f"{listed}\n"
        )


def _skill_line(skill: Skill) -> str:
    where: str = f"`{skill.path}`"
    if skill.files:
        where += f", for {', '.join(skill.files)}"
    if skill.plugin_root:
        where += f", where a `PLUGIN_ROOT` variable is `{skill.plugin_root}`"
    return f"- **{skill.name}** ({where}): {skill.description}"


@dataclass(frozen=True, slots=True)
class _SkillFile:
    path: str
    folder: str
    """The name of its folder, which is the skill's when it gives none."""
    scope: str = ""
    """The folder of the repository it is for."""
    plugin: str = ""
    plugin_root: str = ""


def load_guides(
    paths: Iterable[str],
    read: Callable[[str], bytes],
    only: Collection[str] | None = None,
    plugins: ProjectPlugins | None = None,
) -> ProjectGuides:
    """Find the skills and rules among a repository's ``paths``, and those of its ``plugins``.

    ``only`` names the skills to keep; None keeps all. A plugin's skill is named ``<plugin>:<skill>``.
    """
    plugins = plugins or ProjectPlugins()
    skills: dict[tuple[str, str], Skill] = {}
    paths = sorted(paths)
    rules, problems = _memory(paths, read)

    def parsed(path: str) -> tuple[Mapping[str, Any], str] | None:
        try:
            return _split(read(path).decode("utf-8", "replace"))
        except (FactoryError, yaml.YAMLError) as e:
            problems.append(f"{path} cannot be read: {e}")
            return None

    for path in [*(p for p in paths if _RULE.match(p)), *(r for plugin in plugins.plugins for r in plugin.rules)]:
        if (rule := parsed(path)) is None:
            continue
        when: str | None = _when(rule[0], cursor=not path.startswith(".claude/rules/"))
        if rule[1].strip() and when is not None:
            rules.append(Rule(path, rule[1].strip(), when))
    offered: set[str] = set()
    for file in _skill_files(paths, plugins):
        if (skill := parsed(file.path)) is None:
            continue
        meta, path = skill[0], file.path
        own: str = str(meta.get("name") or file.folder)
        name: str = f"{file.plugin}:{own}" if file.plugin else own
        if only is not None and not {name, own, file.folder} & set(only):
            continue
        if meta.get("disable-model-invocation") is True:  # only a person may start it
            continue
        description: str = " ".join(str(meta.get("description") or "").split())
        if not description:
            problems.append(f"{path} has no description, so an agent cannot tell when to use it")
            continue
        files: tuple[str, ...] = _globs(meta.get("paths") or meta.get("globs"))
        if not files and file.scope:
            files = (f"{file.scope}/**",)
        offered |= {name, own, file.folder}
        kept = Skill(name, description[:MAX_DESCRIPTION_CHARS], path, files, file.plugin_root)
        skills.setdefault((file.scope, name), kept)
    if only is not None:
        problems += [
            f'the step names the skill "{name}", and the repository has none to use'
            for name in only
            if name not in offered
        ]
    return ProjectGuides(tuple(skills.values()), tuple(rules), tuple(problems))


def _skill_files(paths: Iterable[str], plugins: ProjectPlugins) -> list[_SkillFile]:
    """Every ``SKILL.md`` to offer, the project's own first."""
    own: list[tuple[int, _SkillFile]] = []
    for path in paths:
        match: re.Match[str] | None = _SKILL.match(path)
        if match and not any(path.startswith(f"{folder}/") for folder in plugins.folders):
            own.append((_TOOLS.index(match["tool"]), _SkillFile(path, match["name"], match["scope"] or "")))
    own.sort(key=lambda found: found[0])
    return [file for _, file in own] + [
        _SkillFile(path, posixpath.basename(posixpath.dirname(path)), "", plugin.name, plugin.root)
        for plugin in plugins.plugins
        for path in plugin.skills
    ]


def _memory(paths: Collection[str], read: Callable[[str], bytes]) -> tuple[list[Rule], list[str]]:
    """The files of standing instructions, each text once: a repository often keeps one for several tools."""
    rules: list[Rule] = []
    problems: list[str] = []
    seen: set[str] = set()
    for path in (name for name in _MEMORY if name in paths):
        try:
            text: str = read(path).decode("utf-8", "replace").strip()
        except FactoryError as e:
            problems.append(f"{path} cannot be read: {e}")
            continue
        # A link is read as the path it points to, and `@AGENTS.md` alone is Claude Code's way to do the same.
        target: str = posixpath.normpath(posixpath.join(posixpath.dirname(path), text.removeprefix("@")))
        if text and text not in seen and not (target in _MEMORY and target in paths):
            seen.add(text)
            rules.append(Rule(path, text))
    for path in paths:
        folder: re.Match[str] | None = _FOLDER_MEMORY.match(path)
        if folder and path not in _MEMORY:
            rules.append(Rule(path, "", f"before you work on files in {folder['folder']}/"))
    return rules, problems


def _split(text: str) -> tuple[Mapping[str, Any], str]:
    """A file's front matter and the text after it."""
    match: re.Match[str] | None = _FRONT_MATTER.match(text)
    if match is None:
        return {}, text
    meta: object = yaml.safe_load(_BARE_GLOB.sub(lambda m: m[1] + json.dumps(m[2]), match.group(1)))
    return (meta if isinstance(meta, dict) else {}), text[match.end() :]


def _when(meta: Mapping[str, Any], *, cursor: bool) -> str | None:
    """When a rule is to be read: "" for every task, None for never unless a person asks."""
    if cursor and meta.get("alwaysApply") is True:
        return ""
    globs: tuple[str, ...] = _globs(meta.get("globs" if cursor else "paths"))
    if globs:
        return f"before you work on files that match {', '.join(globs)}"
    if not cursor:
        return ""
    description: str = " ".join(str(meta.get("description") or "").split())
    return f"when it is about your task: {description[:MAX_DESCRIPTION_CHARS]}" if description else None


def _globs(value: object) -> tuple[str, ...]:
    items: list[object] = value if isinstance(value, list) else re.split(r",(?![^{}]*\})", str(value)) if value else []
    return tuple(text for item in items if (text := str(item).strip()))
