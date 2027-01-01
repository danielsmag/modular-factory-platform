"""Finding agents: the defaults the app ships, and the drafts in the home's ``agents/``.

A default lives in this package's ``builtin/<name>/`` and is never copied into the home. A draft is
``<home>/agents/<name>/`` with ``agent.yaml``, the prompt files it names, an optional ``tools.py`` and
``evals/cases.yaml``. The folder name is the agent's name. A name that starts with ``_`` or ``.`` is
skipped, so ``_example`` can sit there. A broken folder is reported and the others still load.

Reading is safe: YAML goes through the pipes' safe loader and ``tools.py`` is read with ``ast``, never
imported (see ``mfactory_agents.tools``).

Rules, in one place:

- A draft with a default's name must say ``extends`` (to that name or another default), or be renamed.
- With ``extends``: ``extra_prompt`` is added after the default's prompt, ``extra_tools`` are added to
  its tools, ``prompt`` and ``tools`` replace them, any other key replaces the default's value, and the
  default's eval cases run with the folder's own. ``extends`` names a default only, so one level.
- Without ``extends``: ``prompt`` and ``model`` are required, and ``extra_*`` keys are a mistake.
- With ``a2a`` the agent runs elsewhere: only the keys in ``_REMOTE_KEYS`` go with it, ``outcomes`` is required, and it
  has no eval cases and no default's name.
- A broken draft takes its name away from the default it would have replaced, so the system never
  quietly runs the default when the developer meant their own.

A default's tools would have to be found in the package, which no default needs yet.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any, Final

from mfactory_agents.model import (
    BUILTIN_SOURCE,
    DEFAULT_MAX_STEPS,
    DEFAULT_PASS_RATE,
    AgentKind,
    AgentProblem,
    AgentSet,
    AgentSpec,
    EvalCase,
    Expectation,
    connections_from,
)
from mfactory_agents.schema import agent_schema, cases_schema
from mfactory_agents.tools import tool_problems
from mfactory_core import jsonschema_lite
from mfactory_core.pipes.yaml_format import YamlParseError, parse

FOLDER: Final = "agents"  # in the home repository
AGENT_FILE: Final = "agent.yaml"
TOOLS_FILE: Final = "tools.py"
CASES_FILE: Final = "evals/cases.yaml"
MAX_FILE_CHARS: Final = 200_000
_REMOTE_KEYS: Final[frozenset[str]] = frozenset({"schema", "description", "a2a", "outcomes", "timeout_minutes"})
"""The keys of a remote agent. The others say how the platform runs an agent, and it does not run this one."""
_NAME: Final = re.compile(r"^[a-z][a-z0-9-]*$")


@dataclass(frozen=True, slots=True)
class _Folder:
    """One agent folder as written: checked on its own, with ``extends`` not yet merged."""

    name: str
    label: str
    declaration: Mapping[str, Any]
    prompt: str | None
    extra_prompt: str | None
    tools_source: str
    cases: tuple[EvalCase, ...]
    pass_rate: float | None
    path: Path | None


def _text(item: Traversable) -> str | None:
    """The file's text, or None when there is no such file."""
    return item.read_text(encoding="utf-8") if item.is_file() else None


def _yaml(item: Traversable, label: str, schema: dict[str, Any]) -> dict[str, Any] | list[str]:
    """The file as a mapping that matches ``schema``, or the reasons it does not."""
    text: str | None = _text(item)
    if text is None:
        return [f"{label}: the file is missing"]
    try:
        document: object = parse(text, label)
    except YamlParseError as e:
        return [str(e)]
    if document is None:
        return [f"{label}: the file is empty"]
    errors: list[str] = [
        f"{label}: {where or '(top)'} {message}" for where, message in jsonschema_lite.validate(document, schema)
    ]
    if errors or not isinstance(document, dict):
        return errors or [f"{label}: must be a mapping"]
    return document


def _cases(folder: Traversable, label: str, errors: list[str]) -> tuple[tuple[EvalCase, ...], float | None]:
    """The folder's eval cases and its ``pass_rate`` if it has one. No cases file is no cases."""
    item: Traversable = folder.joinpath("evals", "cases.yaml")
    if not item.is_file():
        return (), None
    where: str = f"{label}/{CASES_FILE}"
    document: dict[str, Any] | list[str] = _yaml(item, where, cases_schema())
    if isinstance(document, list):
        errors += document
        return (), None
    cases: list[EvalCase] = []
    for raw in document["cases"]:
        if any(case.name == raw["name"] for case in cases):
            errors.append(f'{where}: case "{raw["name"]}" is given twice')
        expect: Mapping[str, Any] = raw["expect"]
        cases.append(
            EvalCase(
                name=raw["name"],
                input=raw["input"],
                expect=Expectation(
                    outcome=expect.get("outcome"),
                    contains=tuple(expect.get("contains", ())),
                    tools=tuple(expect.get("tools", ())),
                    judge=expect.get("judge"),
                ),
            )
        )
    return tuple(cases), document.get("pass_rate")


def _read_folder(folder: Traversable, name: str, label: str, path: Path | None) -> _Folder | list[str]:
    """One agent folder, or every reason it cannot be used. Does not look at ``extends`` yet."""
    where: str = f"{label}/{AGENT_FILE}"
    declaration: dict[str, Any] | list[str] = _yaml(folder.joinpath(AGENT_FILE), where, agent_schema())
    if isinstance(declaration, list):
        return declaration
    errors: list[str] = []
    texts: dict[str, str | None] = {}
    for key in ("prompt", "extra_prompt"):
        texts[key] = _text(folder.joinpath(declaration[key])) if key in declaration else None
        if key in declaration and texts[key] is None:
            errors.append(f"{where}: {key} is {declaration[key]}, which is not a file in {label}")
    tools_source: str = _text(folder.joinpath(TOOLS_FILE)) or ""
    names: list[str] = [*declaration.get("tools", ()), *declaration.get("extra_tools", ())]
    errors += tool_problems(names, tools_source, f"{label}/{TOOLS_FILE}")
    cases, pass_rate = _cases(folder, label, errors)
    if errors:
        return errors
    return _Folder(
        name=name,
        label=label,
        declaration=declaration,
        prompt=texts["prompt"],
        extra_prompt=texts["extra_prompt"],
        tools_source=tools_source,
        cases=cases,
        pass_rate=pass_rate,
        path=path,
    )


def _remote(folder: _Folder) -> AgentSpec | list[str]:
    """The remote agent the folder describes, or what is wrong with it."""
    declared: Mapping[str, Any] = folder.declaration
    where: str = f"{folder.label}/{AGENT_FILE}"
    errors: list[str] = [
        f"{where}: {key} says how the platform runs an agent, and with `a2a` the agent runs elsewhere"
        for key in declared
        if key not in _REMOTE_KEYS
    ]
    if "outcomes" not in declared:
        errors.append(f"{where}: outcomes is missing. The agent is asked to end its answer with one of them")
    if folder.cases:
        errors.append(f"{folder.label}/{CASES_FILE}: a remote agent cannot be evaluated here: remove its cases")
    return errors or AgentSpec(
        name=folder.name,
        kind="remote",
        description=declared.get("description", ""),
        model="",
        base_prompt="",
        extra_prompt="",
        tools=(),
        outcomes=tuple(declared["outcomes"]),
        max_steps=DEFAULT_MAX_STEPS,
        timeout_minutes=declared.get("timeout_minutes"),
        a2a=declared["a2a"],
        cases=(),
        pass_rate=DEFAULT_PASS_RATE,
        source=folder.label,
        folder=folder.path,
    )


def _resolve(folder: _Folder, defaults: Mapping[str, AgentSpec], *, builtin: bool) -> AgentSpec | list[str]:
    """The agent the folder describes, with ``extends`` merged in, or what is wrong with it."""
    declared: Mapping[str, Any] = folder.declaration
    where: str = f"{folder.label}/{AGENT_FILE}"
    extends: str | None = declared.get("extends")
    errors: list[str] = []
    base: AgentSpec | None = None
    if extends is None:
        for key in ("extra_prompt", "extra_tools"):
            if key in declared:
                errors.append(f"{where}: {key} adds to a default agent, so it needs `extends: <default>`")
        for key in ("prompt", "model"):
            if key not in declared:
                errors.append(f"{where}: {key} is missing. Without `extends` the agent must say it")
    elif builtin:
        errors.append(f"{where}: a default agent cannot extend another")
    elif extends not in defaults:
        known: str = ", ".join(defaults) or "none"
        errors.append(f'{where}: extends "{extends}", which is not a default agent. Defaults: {known}')
    else:
        base = defaults[extends]
    if errors:
        return errors
    kind: AgentKind = "default" if builtin else "custom" if base is None else "extends"
    own: dict[str, EvalCase] = {case.name: case for case in folder.cases}
    cases: dict[str, EvalCase] = {case.name: case for case in base.cases} if base else {}
    tools: tuple[str, ...] = tuple(declared["tools"]) if "tools" in declared else (base.tools if base else ())
    spec: AgentSpec = AgentSpec(
        name=folder.name,
        kind=kind,
        description=declared.get("description", base.description if base else ""),
        model=declared.get("model", base.model if base else ""),
        base_prompt=(folder.prompt if folder.prompt is not None else base.base_prompt if base else "").strip(),
        extra_prompt=(folder.extra_prompt or "").strip(),
        tools=tuple(dict.fromkeys([*tools, *declared.get("extra_tools", ())])),
        outcomes=tuple(declared["outcomes"]) if "outcomes" in declared else (base.outcomes if base else ()),
        max_steps=declared.get("max_steps", base.max_steps if base else DEFAULT_MAX_STEPS),
        workspace=declared.get("workspace", base.workspace if base else "none"),
        key=declared.get("key", base.key if base else None),
        connections={**(base.connections if base else {}), **connections_from(declared.get("connections", {}))},
        timeout_minutes=declared.get("timeout_minutes", base.timeout_minutes if base else None),
        max_tokens_total=declared.get("max_tokens_total", base.max_tokens_total if base else None),
        cases=tuple((cases | own).values()),
        pass_rate=folder.pass_rate if folder.pass_rate is not None else base.pass_rate if base else DEFAULT_PASS_RATE,
        source=BUILTIN_SOURCE if builtin else folder.label,
        extends=extends,
        folder=folder.path,
        tools_source=folder.tools_source,
    )
    errors = _case_problems(spec, folder.label)
    return errors or spec


def _case_problems(spec: AgentSpec, label: str) -> list[str]:
    """Cases that expect something this agent cannot do: an outcome it does not declare, a tool it lacks."""
    errors: list[str] = []
    for case in spec.cases:
        outcome: str | None = case.expect.outcome
        if outcome is not None and outcome not in spec.outcomes:
            declared: str = ", ".join(spec.outcomes) or "none"
            errors.append(
                f'{label}: eval case "{case.name}" expects outcome {outcome}. The agent\'s outcomes: {declared}'
            )
        for tool in case.expect.tools:
            if tool not in spec.tools and tool.partition("__")[0] not in spec.connections:
                have: str = ", ".join(spec.tools) or "none"
                errors.append(f'{label}: eval case "{case.name}" expects tool {tool}. The agent\'s tools: {have}')
    return errors


def _folders(root: Traversable) -> list[Traversable]:
    """The agent folders directly in ``root``, in name order. A name that starts with ``_`` or ``.`` is skipped."""
    if not root.is_dir():
        return []
    return sorted(
        (item for item in root.iterdir() if item.is_dir() and not item.name.startswith(("_", "."))),
        key=lambda item: item.name,
    )


def _folder_files(folder: Traversable, prefix: str) -> dict[str, str]:
    """Text files under ``folder``, by path. Skips hidden files, caches, symlinks, binary files and huge ones."""
    found: dict[str, str] = {}
    for item in folder.iterdir():
        if item.name.startswith(".") or item.name == "__pycache__" or (isinstance(item, Path) and item.is_symlink()):
            continue
        path: str = f"{prefix}{item.name}"
        if item.is_dir():
            found |= _folder_files(item, f"{path}/")
            continue
        try:
            text: str = item.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if len(text) <= MAX_FILE_CHARS:
            found[path] = text
    return found


def _agent(
    folder: Traversable, label: str, path: Path | None, defaults: Mapping[str, AgentSpec], *, builtin: bool
) -> AgentSpec | list[str]:
    """The agent in one folder, or every reason it cannot be used."""
    name: str = folder.name
    if not _NAME.match(name):
        return [f"{label}: the folder name must be lowercase letters, digits and hyphens"]
    read: _Folder | list[str] = _read_folder(folder, name, label, path)
    if isinstance(read, list):
        return read
    remote: bool = "a2a" in read.declaration
    if remote and name in defaults:
        return [
            f'{label}/{AGENT_FILE}: "{name}" is a default agent, and a remote one cannot replace it: rename the folder'
        ]
    if remote:
        return _remote(read)
    if not builtin and name in defaults and "extends" not in read.declaration:
        return [
            f'{label}/{AGENT_FILE}: "{name}" is a default agent, managed by the app. '
            f"Add `extends: {name}` to build on it, or rename the folder"
        ]
    return _resolve(read, defaults, builtin=builtin)


def _record(
    found: dict[str, AgentSpec], problems: list[AgentProblem], name: str, result: AgentSpec | list[str]
) -> None:
    if isinstance(result, list):
        problems.extend(AgentProblem(name, message) for message in result)
    else:
        found[name] = result


class AgentLoader:
    """Reads the default agents and a home's ``agents/`` folder, then merges every ``extends``."""

    def __init__(self, builtin: Traversable | None = None) -> None:
        self._builtin: Traversable = builtin or files("mfactory_agents").joinpath("builtin")

    def load(self, home: Path | None) -> AgentSet:
        """The default agents and, when there is a ``home``, its drafts."""
        problems: list[AgentProblem] = []
        defaults: dict[str, AgentSpec] = {}
        for item in _folders(self._builtin):
            result = _agent(item, f"{BUILTIN_SOURCE}:{item.name}", None, defaults, builtin=True)
            _record(defaults, problems, item.name, result)
        agents: dict[str, AgentSpec] = dict(defaults)
        if home is not None:
            root: Path = Path(home).resolve() / FOLDER
            for item in _folders(root):
                agents.pop(item.name, None)  # a draft takes the name of a default, working or not
                result = _agent(item, f"{FOLDER}/{item.name}", root / item.name, defaults, builtin=False)
                _record(agents, problems, item.name, result)
        return AgentSet(agents=agents, problems=tuple(problems))

    def files(self, agent: AgentSpec) -> dict[str, str]:
        """The text of every file in the agent's folder, by path: a draft's folder, or a default's in the package."""
        folder: Traversable = agent.folder or self._builtin.joinpath(agent.name)
        return dict(sorted(_folder_files(folder, "").items()))
