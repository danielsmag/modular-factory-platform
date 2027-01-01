"""The skills kit: files that teach a coding tool how to work with the platform (ADR 0031).

The skills are the folders in ``mfactory_core/skills/``. ``mfactory-cli skills install`` copies them where a coding tool
looks. ``.mfactory-skills.json``, next to the copies, keeps the release they came from and a hash of each file, so an
update replaces only what nobody edited.
"""

import hashlib
import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from importlib.resources import files
from pathlib import Path, PurePosixPath
from typing import Any, Final, Literal

from mfactory_core.errors import FactoryError
from mfactory_core.home import starter_tree

MANIFEST: Final = ".mfactory-skills.json"
PREFIX: Final = "mfactory-"
"""Every skill's folder starts with this, so a skill of the user's own is never touched."""


class Tool(StrEnum):
    """A coding tool that reads skills."""

    CLAUDE = "claude"
    CURSOR = "cursor"
    CODEX = "codex"


FOLDERS: Final[Mapping[Tool, str]] = {
    Tool.CLAUDE: ".claude/skills",
    Tool.CURSOR: ".cursor/skills",
    Tool.CODEX: ".agents/skills",
}
"""Where each tool looks, in a repository and in the user's own folder alike."""

type SkillResult = Literal["created", "updated", "unchanged", "kept", "deleted by you", "removed"]


class SkillError(FactoryError):
    """The skills cannot be installed or updated there."""


@dataclass(frozen=True, slots=True)
class SkillFile:
    path: str
    """From the folder of skills: ``mfactory-ask/SKILL.md``."""
    result: SkillResult
    """``kept``: the user changed it, so it was left as it is."""


@dataclass(frozen=True, slots=True)
class _Manifest:
    version: str
    hashes: Mapping[str, str]


def targets(root: Path, tools: Collection[Tool]) -> list[Path]:
    """The folders of skills under ``root`` for ``tools``. Two that are one by a link are one.

    Cursor reads Claude Code's folder too, so with both chosen it gets none of its own: it would list each skill twice.
    """
    chosen: list[Tool] = [t for t in Tool if t in tools and not (t is Tool.CURSOR and Tool.CLAUDE in tools)]
    return distinct([root / FOLDERS[tool] for tool in chosen])


def distinct(folders: Sequence[Path]) -> list[Path]:
    """``folders`` without those that are another one by a link."""
    return list({folder.resolve(): folder for folder in folders}.values())


def shipped_skills() -> dict[str, str]:
    """The text of each file of the kit in this release, by path."""
    tree = starter_tree(files("mfactory_core").joinpath("skills"), "")
    return {path: read() for path, read in sorted(tree.items())}


def _hash(content: bytes) -> str:
    """The same for a file that git checked out with Windows line ends."""
    return hashlib.sha256(content.replace(b"\r\n", b"\n")).hexdigest()


def _is_ours(path: str) -> bool:
    """Whether a manifest may name ``path``. It is a file in git: it must not point outside the skills."""
    parts: tuple[str, ...] = PurePosixPath(path).parts
    return len(parts) > 1 and parts[0].startswith(PREFIX) and ".." not in parts


class SkillKit:
    """The skills of one release, as they are written into a folder of skills such as ``.claude/skills``."""

    def __init__(self, version: str, skills: Mapping[str, str]) -> None:
        self._version = version
        self._skills = skills

    def installed_version(self, target: Path) -> str | None:
        """The release whose kit is in ``target``, or None when there is none."""
        found: _Manifest | None = self._read(target)
        return None if found is None else found.version

    def conflicts(self, target: Path) -> list[str]:
        """The files an install would find in its way: there already, different, and not written by an install."""
        found: _Manifest | None = self._read(target)
        known: Mapping[str, str] = {} if found is None else found.hashes
        return [
            path
            for path, text in self._skills.items()
            if path not in known
            and (target / path).exists()
            and _hash((target / path).read_bytes()) != _hash(text.encode())
        ]

    def install(self, target: Path, *, force: bool = False) -> list[SkillFile]:
        """Write the kit into ``target``, with the files the user deleted. A file they changed stays, unless ``force``.
        Raises SkillError, and writes nothing, when a file of another origin is in the way."""
        in_the_way: list[str] = [] if force else self.conflicts(target)
        if in_the_way:
            named: str = ", ".join(in_the_way)
            raise SkillError(f"{target} has files that no install wrote: {named}. --force replaces them")
        return self._write(target, self._read(target), force=force, restore=True)

    def update(self, target: Path, *, force: bool = False) -> list[SkillFile]:
        """Bring an installed kit to this release. A file the user changed stays, unless ``force``, and one they deleted
        stays deleted. What this release no longer has is removed, if they did not change it."""
        found: _Manifest | None = self._read(target)
        if found is None:
            raise SkillError(f"no skills are installed in {target}. Run `mfactory-cli skills install`")
        return self._write(target, found, force=force, restore=False)

    def _write(self, target: Path, before: _Manifest | None, *, force: bool, restore: bool) -> list[SkillFile]:
        known: Mapping[str, str] = {} if before is None else before.hashes
        hashes: dict[str, str] = {}
        results: list[SkillFile] = []
        for path, text in self._skills.items():
            result: SkillResult = self._write_one(target / path, text, known.get(path), force=force, restore=restore)
            if result != "kept":
                hashes[path] = _hash(text.encode())
            elif path in known:
                hashes[path] = known[path]  # still what was written, so it stays known as changed
            results.append(SkillFile(path, result))
        for path in sorted(set(known) - set(self._skills)):
            file: Path = target / path
            if not file.exists():
                continue
            if not force and _hash(file.read_bytes()) != known[path]:
                results.append(SkillFile(path, "kept"))  # and no longer in the manifest: it is the user's now
                continue
            file.unlink()
            for folder in file.relative_to(target).parents[:-1]:
                if not any((target / folder).iterdir()):
                    (target / folder).rmdir()
            results.append(SkillFile(path, "removed"))
        target.mkdir(parents=True, exist_ok=True)
        body: str = json.dumps({"version": self._version, "files": hashes}, indent=2)
        (target / MANIFEST).write_text(body + "\n", encoding="utf-8")
        return results

    @staticmethod
    def _write_one(file: Path, text: str, written: str | None, *, force: bool, restore: bool) -> SkillResult:
        there: bool = file.exists()
        if there:
            now: str = _hash(file.read_bytes())
            if now == _hash(text.encode()):
                return "unchanged"
            if now != written and not force:
                return "kept"
        elif written is not None and not restore:
            return "deleted by you"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        return "updated" if there else "created"

    @staticmethod
    def _read(target: Path) -> _Manifest | None:
        path: Path = target / MANIFEST
        if not path.is_file():
            return None
        try:
            data: Any = json.loads(path.read_text(encoding="utf-8"))
            hashes: dict[str, str] = {str(name): str(value) for name, value in data["files"].items()}
            version: str = str(data["version"])
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            raise SkillError(f"{path} cannot be read. Delete it and run `mfactory-cli skills install --force`") from e
        return _Manifest(version, {name: value for name, value in hashes.items() if _is_ours(name)})
