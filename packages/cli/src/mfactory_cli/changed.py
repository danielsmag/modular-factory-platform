"""Which agents have uncommitted changes, for ``eval --changed``."""

import subprocess
from pathlib import Path, PurePosixPath

from mfactory_agents import FOLDER, AgentError


def _git(home: Path, *args: str) -> str:
    try:
        done = subprocess.run(  # noqa: S603 - git, with arguments this module chose
            ["git", *args], cwd=home, capture_output=True, text=True, encoding="utf-8", check=False
        )
    except FileNotFoundError:
        raise AgentError("--changed needs git, which is not installed") from None
    if done.returncode != 0:
        raise AgentError(f"--changed needs the home to be a git repository: {done.stderr.strip() or 'git failed'}")
    return done.stdout


def changed_agent_names(home: Path) -> list[str]:
    """The names of the agents whose folder has changes in git that are not committed: edited, added or removed."""
    prefix: str = _git(home, "rev-parse", "--show-prefix").strip()  # the home's place in the repository
    entries: list[str] = _git(home, "status", "--porcelain=v1", "-z", "--", FOLDER).split("\0")
    paths: list[str] = []
    index: int = 0
    while index < len(entries) and entries[index]:
        status, path = entries[index][:2], entries[index][3:]
        paths.append(path)
        if status[0] in "RC":  # a rename or copy is followed by the path it came from
            index += 1
            paths.append(entries[index])
        index += 1
    names: set[str] = set()
    for path in paths:
        parts: tuple[str, ...] = PurePosixPath(path.removeprefix(prefix)).parts
        if len(parts) >= 2 and parts[0] == FOLDER:
            names.add(parts[1])
    return sorted(names)
