"""The policies of a home: which tool calls an agent's run may make (ADR 0027).

``policies/<name>.yaml`` permits and forbids tools, and says at its top which runs it is attached to: by agent, team,
pipe or project. A call goes through when some policy that applies to the run permits it and none forbids it. A home
with no ``policies/`` folder has no policies. A file that cannot be read is an error, never a policy left out.

Reading them needs only PyYAML; a runner asks a ``ToolGuard`` before each call and knows nothing else of them.
"""

from collections.abc import Callable
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Final, Literal, Protocol

from mfactory_agents.model import AgentError
from mfactory_agents.schema import policy_schema
from mfactory_core.jsonschema_lite import Validator
from mfactory_core.pipes.yaml_format import YamlParseError, parse

FOLDER: Final = "policies"

type Mode = Literal["enforce", "log"]


class PolicyError(AgentError):
    """A policy file cannot be read, or is not a policy."""


@dataclass(frozen=True, slots=True)
class RunScope:
    """What a run is part of: what a policy can be attached to."""

    agent: str
    project: str
    pipe: str
    teams: frozenset[str]
    """The team the job is assigned to and the team that owns its project, by id."""


@dataclass(frozen=True, slots=True)
class Decision:
    """What the policies say about one tool call."""

    tool: str
    allowed: bool = True
    policy: str = ""
    """The policy that forbids. "" when the call is allowed, or when no policy permits it."""
    reason: str = ""
    """That policy's description."""
    logged_only: bool = False
    """The call goes through, and the trace says it would have been refused."""

    @property
    def message(self) -> str:
        """What the model is told, or what the trace says. "" for a call nothing is against."""
        if self.allowed and not self.logged_only:
            return ""
        verb: str = "would be refused" if self.logged_only else "refused"
        if not self.policy:
            return f"{verb}: no policy permits {self.tool}"
        why: str = f": {self.reason}" if self.reason else ""
        return f"{verb} by {self.policy}{why}"


type ToolGuard = Callable[[str, bool], Decision]
"""What a runner asks before each tool call: the tool's name, and whether it can change something."""


@dataclass(frozen=True, slots=True)
class Entry:
    """One line of ``permit`` or ``forbid``: tool names and ``*`` patterns."""

    tools: tuple[str, ...]
    excepted: tuple[str, ...] = ()
    writing: bool = False
    """Only the named tools that can change something."""

    def matches(self, tool: str, writing: bool) -> bool:
        if self.writing and not writing:
            return False
        if any(fnmatchcase(tool, pattern) for pattern in self.excepted):
            return False
        return any(fnmatchcase(tool, pattern) for pattern in self.tools)


@dataclass(frozen=True, slots=True)
class Policy:
    name: str
    description: str = ""
    enabled: bool = True
    mode: Mode = "enforce"
    """``log``: its ``forbid`` entries refuse nothing, and the trace says what they would have."""
    agents: frozenset[str] | None = None
    """None: every agent."""
    excepted: frozenset[str] = frozenset()
    teams: frozenset[str] | None = None
    pipes: frozenset[str] | None = None
    projects: frozenset[str] | None = None
    permit: tuple[Entry, ...] = ()
    forbid: tuple[Entry, ...] = ()

    def applies(self, scope: RunScope) -> bool:
        """Whether the policy is attached to the run. Every attachment it names has to match."""
        return (
            scope.agent not in self.excepted
            and (self.agents is None or scope.agent in self.agents)
            and (self.teams is None or bool(self.teams & scope.teams))
            and (self.pipes is None or scope.pipe in self.pipes)
            and (self.projects is None or scope.project in self.projects)
        )


class PolicyEngine(Protocol):
    """Decides one tool call. ``PolicySet`` is the one implementation."""

    def decide(self, scope: RunScope, tool: str, *, writing: bool) -> Decision: ...


@dataclass(frozen=True, slots=True)
class PolicySet:
    """The policies of one home, as they were when they were read."""

    policies: tuple[Policy, ...]
    mode: Mode = "enforce"
    """``log``: nothing is refused, whatever a policy says."""

    def decide(self, scope: RunScope, tool: str, *, writing: bool) -> Decision:
        applying: list[Policy] = [policy for policy in self.policies if policy.applies(scope)]
        forbidding: list[Policy] = [p for p in applying if any(e.matches(tool, writing) for e in p.forbid)]
        enforced: Policy | None = next((p for p in forbidding if p.mode == "enforce" and self.mode == "enforce"), None)
        if enforced is not None:
            return Decision(tool, False, enforced.name, enforced.description)
        permitted: bool = any(e.matches(tool, writing) for p in applying for e in p.permit)
        if not permitted and self.mode == "enforce":
            return Decision(tool, False)
        if forbidding:
            return Decision(tool, True, forbidding[0].name, forbidding[0].description, logged_only=True)
        return Decision(tool, logged_only=not permitted)


def read_policies(home: Path) -> tuple[list[Policy], list[str]]:
    """Every policy of the home that can be read, switched off ones too, by file name; and what is wrong with the
    rest. Both are empty for a home with no ``policies/`` folder."""
    folder: Path = home / FOLDER
    if not folder.exists():
        return [], []
    try:
        files: list[Path] = sorted(
            f for f in folder.iterdir() if f.suffix in (".yaml", ".yml") and not f.name.startswith((".", "_"))
        )
    except OSError as e:
        return [], [f"cannot read {FOLDER}/: {e}"]
    found: list[Policy] = []
    problems: list[str] = []
    for path in files:
        try:
            found.append(_read(path, f"{FOLDER}/{path.name}"))
        except PolicyError as e:
            problems.append(str(e))
    return found, problems


def load_policies(home: Path, mode: Mode = "enforce") -> PolicySet | None:
    """The policies a run is checked against. None when the home has no ``policies/`` folder. Raises PolicyError
    when any file cannot be read."""
    if not (home / FOLDER).exists():
        return None
    found, problems = read_policies(home)
    if problems:
        raise PolicyError("; ".join(problems))
    return PolicySet(tuple(policy for policy in found if policy.enabled), mode)


def _read(path: Path, label: str) -> Policy:
    """The policy in ``path``."""
    try:
        document: object = parse(path.read_text(encoding="utf-8"), label)
    except (OSError, UnicodeDecodeError) as e:
        raise PolicyError(f"cannot read {label}: {e}") from e
    except YamlParseError as e:
        raise PolicyError(str(e)) from e
    problems: list[tuple[str, str]] = Validator(policy_schema()).errors(document)
    if problems:
        raise PolicyError("; ".join(f"{label}: {where or 'the file'} {what}" for where, what in problems))
    assert isinstance(document, dict)  # the schema says so
    agents: object = document.get("agents", "*")
    return Policy(
        name=path.stem,
        description=" ".join(str(document.get("description", "")).split()),
        enabled=document.get("enabled", True),
        mode=document.get("mode", "enforce"),
        agents=None if agents == "*" else frozenset(document["agents"]),
        excepted=frozenset(document.get("except", ())),
        teams=_names(document, "teams"),
        pipes=_names(document, "pipes"),
        projects=_names(document, "projects"),
        permit=tuple(map(_entry, document.get("permit", ()))),
        forbid=tuple(map(_entry, document.get("forbid", ()))),
    )


def _names(document: dict[str, Any], key: str) -> frozenset[str] | None:
    return frozenset(document[key]) if key in document else None


def _entry(line: dict[str, Any]) -> Entry:
    return Entry(tuple(line["tools"]), tuple(line.get("except", ())), line.get("writing", False))
