""".gitignore rules, so that what a command leaves in a workspace (``node_modules/``, caches) is not committed.

Only what a repository's own ``.gitignore`` files say: no ``.git/info/exclude`` and no global file. A pattern is
turned into a regular expression once; the walk of a workspace asks each folder's rules in turn.
"""

import re
from dataclasses import dataclass
from typing import Final

_CLASS: Final = re.compile(r"\[(!?)((?:\\.|[^\]\\])+)\]")


@dataclass(frozen=True, slots=True)
class _Rule:
    pattern: re.Pattern[str]
    negated: bool
    directories_only: bool
    anchored: bool
    """It has a slash in it, so it is matched against the path from its folder and not against the name alone."""


def _regex(glob: str) -> str:
    """A gitignore glob as a regular expression: ``*`` and ``?`` stay inside a name, ``**`` crosses folders."""
    out: list[str] = []
    i = 0
    while i < len(glob):
        char: str = glob[i]
        if glob.startswith("**/", i) and (i == 0 or glob[i - 1] == "/"):
            out.append("(?:.*/)?")
            i += 3
            continue
        if glob.startswith("/**", i) and i + 3 == len(glob):
            out.append("/.*")
            break
        if char == "*":
            stars: int = len(glob[i:]) - len(glob[i:].lstrip("*"))
            out.append(".*" if stars > 1 else "[^/]*")
            i += stars
            continue
        if char == "?":
            out.append("[^/]")
        elif char == "\\" and i + 1 < len(glob):
            i += 1
            out.append(re.escape(glob[i]))
        elif char == "[" and (found := _CLASS.match(glob, i)):
            out.append("[" + ("^" if found.group(1) else "") + found.group(2).replace("\\", "\\\\") + "]")
            i = found.end()
            continue
        else:
            out.append(re.escape(char))
        i += 1
    return "".join(out)


def _rule(line: str) -> _Rule | None:
    line = line.rstrip("\r\n")
    if not line.endswith("\\ "):
        line = line.rstrip(" ")
    if not line or line.startswith("#"):
        return None
    negated: bool = line.startswith("!")
    if negated or line.startswith(("\\!", "\\#")):
        line = line[1:]
    directories_only: bool = line.endswith("/")
    line = line.rstrip("/")
    if not line:
        return None
    anchored: bool = "/" in line
    return _Rule(re.compile(_regex(line.lstrip("/"))), negated, directories_only, anchored)


class IgnoreRules:
    """The rules of one ``.gitignore``, for paths written from the folder that holds it."""

    def __init__(self, text: str) -> None:
        self._rules: list[_Rule] = [rule for line in text.splitlines() if (rule := _rule(line)) is not None]

    def verdict(self, path: str, *, is_directory: bool) -> bool | None:
        """True when ``path`` is ignored, False when a later rule brought it back, None when no rule says."""
        name: str = path.rsplit("/", 1)[-1]
        decided: bool | None = None
        for rule in self._rules:  # the last rule that matches wins
            if rule.directories_only and not is_directory:
                continue
            if rule.pattern.fullmatch(path if rule.anchored else name):
                decided = not rule.negated
        return decided
