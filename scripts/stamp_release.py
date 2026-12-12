"""Stamp a release's version into the packages published to PyPI, and pin them to each other.

The packages carry ``version = "0.0.0"``. The release workflow runs this on a checkout of the release's
tag, then builds the wheels. ``mfactory-cli`` needs ``mfactory-agents``, ``mfactory-core`` and
``mfactory-sdk``, so each dependency on one of those projects becomes ``==<version>``: a pip install of
one release is that release's code, and ``pip install mfactory-cli==X`` matches a platform running X.

    python scripts/stamp_release.py 0.23.0

A package that the tag does not have (an older release) is skipped. The release workflow runs scripts
on whatever Python the runner has, so this one uses only the standard library, and nothing newer than 3.11.
"""

import re
import sys
import tomllib
from pathlib import Path

PUBLISHED: tuple[str, ...] = ("sdk", "core", "agents", "cli")
"""The packages under ``packages/`` that are published to PyPI, as ``mfactory-<name>``."""
PROJECTS: frozenset[str] = frozenset(f"mfactory-{name}" for name in PUBLISHED)
_NAME: re.Pattern[str] = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
# The array's closing bracket ends a line; the ones inside it, as in `mfactory-agents[run]`, do not.
_DEPENDENCIES: re.Pattern[str] = re.compile(r"^dependencies = \[.*?\]$", re.DOTALL | re.MULTILINE)


def pinned(requirement: str, version: str) -> str | None:
    """``requirement`` fixed to ``version`` when it names a published project, else None.

    ``mfactory-agents[run]`` becomes ``mfactory-agents[run]==0.23.0``.
    """
    name: re.Match[str] | None = _NAME.match(requirement)
    if name is None or name.group(0) not in PROJECTS:
        return None
    return f"{requirement}=={version}"


def stamp(root: Path, version: str) -> list[str]:
    """Stamp ``version`` into each published package's ``pyproject.toml`` under ``root``. Returns the packages done."""
    done: list[str] = []
    for package in PUBLISHED:
        path: Path = root / "packages" / package / "pyproject.toml"
        if not path.is_file():
            continue
        text: str = path.read_text(encoding="utf-8")
        if '\nversion = "0.0.0"\n' not in text:
            raise SystemExit(f'{path}: no `version = "0.0.0"` line to stamp')
        text = text.replace('\nversion = "0.0.0"\n', f'\nversion = "{version}"\n', 1)
        block: re.Match[str] | None = _DEPENDENCIES.search(text)
        if block is not None:  # only [project]'s dependencies: not the package's own name, not an extra
            stamped: str = block.group(0)
            for requirement in tomllib.loads(text)["project"].get("dependencies", []):
                pin: str | None = pinned(requirement, version)
                if pin is not None:
                    stamped = stamped.replace(f'"{requirement}"', f'"{pin}"', 1)
            text = text[: block.start()] + stamped + text[block.end() :]
        path.write_text(text, encoding="utf-8")
        done.append(package)
    return done


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not re.fullmatch(r"\d+\.\d+\.\d+", argv[1]):
        print("usage: stamp_release.py X.Y.Z", file=sys.stderr)
        return 2
    print("stamped", ", ".join(stamp(Path.cwd(), argv[1])) or "nothing")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
