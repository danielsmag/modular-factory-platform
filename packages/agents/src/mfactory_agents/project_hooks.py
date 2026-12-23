"""The hooks a project keeps for Claude Code or Cursor, run around an agent's workspace tools.

A hook is a command that is given the event as JSON on its standard input, and answers with its exit code or with JSON.
The commands run where every command of a job runs, in the sandbox, which holds no secret. A project that has both
files has both run, and then those of its plugins (``project_plugins.py``), whose folder is in ``CLAUDE_PLUGIN_ROOT``
and ``CURSOR_PLUGIN_ROOT``.

=================  =============================  ====================================================================
When               ``.claude/settings.json``      ``.cursor/hooks.json``
=================  =============================  ====================================================================
The agent starts   ``SessionStart``               ``sessionStart``
Before a call      ``PreToolUse``                 ``preToolUse``, ``beforeShellExecution``, ``beforeReadFile``
After a call       ``PostToolUse``                ``postToolUse``, ``afterShellExecution``, ``afterFileEdit``
=================  =============================  ====================================================================

Before a call, exit code 2 or a ``deny`` refuses it, and the agent is given the reason; so does an ``ask``, as no person
is there to answer. What a hook says at the start or after a call is added to the input or the tool's answer.

A hook sees its own tool's names (``Bash`` or ``Shell``) and fields, so a project's hooks work as they are. As there, a
hook that fails in any other way does not stop the call, unless Cursor's ``failClosed`` is on; the run's trace says so.
Not run, and named in the trace: other events, hooks that are not a ``command``, and Claude Code's with ``if`` or
``args``. A hook cannot rewrite a call (``updatedInput``) or set variables for later hooks (``env``).
"""

import functools
import inspect
import json
import re
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from mfactory_agents.runner import AgentTool
from mfactory_agents.workspace_tools import CommandOutput
from mfactory_core.errors import FactoryError

CLAUDE_FILE: Final = ".claude/settings.json"
CURSOR_FILE: Final = ".cursor/hooks.json"
CLAUDE_EVENTS: Final = ("SessionStart", "PreToolUse", "PostToolUse")
_CURSOR_BEFORE: Final = ("preToolUse", "beforeShellExecution", "beforeReadFile")
CURSOR_EVENTS: Final = ("sessionStart", *_CURSOR_BEFORE, "postToolUse", "afterShellExecution", "afterFileEdit")
_START_EVENTS: Final = ("SessionStart", "sessionStart")
_BEFORE_EVENTS: Final = ("PreToolUse", *_CURSOR_BEFORE)
HOOK_TIMEOUT_SECONDS: Final = 60.0
MAX_TIMEOUT_SECONDS: Final = 600.0
MAX_HOOK_CHARS: Final = 10_000
_BLOCK: Final = 2
_ARG_CHARS: Final = 60_000
"""Linux refuses one argument of 128 KiB, so a long event goes in as several."""

# The event is this script's arguments. A hook's stderr is its reason when it blocks, and would spoil its JSON when it
# does not, so it is printed only for a failure.
_SCRIPT: Final = """\
hook=$1; plugin=$2; start=$3; shift 3
CLAUDE_PROJECT_DIR=$PWD; CURSOR_PROJECT_DIR=$PWD; export CLAUDE_PROJECT_DIR CURSOR_PROJECT_DIR
if [ -n "$plugin" ]; then
  CLAUDE_PLUGIN_ROOT=$PWD/$plugin; CURSOR_PLUGIN_ROOT=$CLAUDE_PLUGIN_ROOT; CLAUDE_PLUGIN_DATA=$HOME/plugin-data/$plugin
  export CLAUDE_PLUGIN_ROOT CURSOR_PLUGIN_ROOT CLAUDE_PLUGIN_DATA
  mkdir -p "$CLAUDE_PLUGIN_DATA"
fi
cd "$start" || exit 1
errors=$(mktemp) || exit 1
printf %s "$@" | sh -c "$hook" 2>"$errors"
code=$?
[ "$code" -eq 0 ] || cat "$errors"
rm -f "$errors"
exit "$code"
"""

type RunCommand = Callable[[list[str], float], CommandOutput]
"""Runs a program in the repository's root for at most so many seconds."""
type ReadFile = Callable[[str], bytes]


@dataclass(frozen=True, slots=True)
class Hook:
    event: str
    matcher: str
    command: str
    timeout: float = HOOK_TIMEOUT_SECONDS
    fail_closed: bool = False
    """A failure of the hook refuses the call."""
    plugin_root: str = ""
    """The folder of the plugin it is part of, if it is."""

    @property
    def is_cursor(self) -> bool:
        return self.event in CURSOR_EVENTS

    def matches(self, name: str) -> bool:
        """Nothing or ``*`` is everything, and the rest an expression. To Claude Code plain names are exact."""
        if self.matcher in ("", "*"):
            return True
        if not self.is_cursor and re.fullmatch(r"[\w\s|,-]+", self.matcher):
            return name in re.split(r"\s*[|,]\s*", self.matcher.strip())
        return re.search(self.matcher, name) is not None


@dataclass(frozen=True, slots=True)
class _Event:
    """One event as one of the tools would send it. ``subject`` is what a hook's matcher is tried on."""

    name: str
    subject: str
    fields: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class _Verdict:
    blocked: bool = False
    text: str = ""


def parse_hooks(
    file: str, content: bytes, *, cursor: bool | None = None, plugin_root: str = ""
) -> tuple[list[Hook], list[str]]:
    """The hooks of ``CLAUDE_FILE``, ``CURSOR_FILE`` or a plugin, and a line for each thing in it that will not run.

    ``cursor`` says which tool a plugin's file is for; the two files are known by their names.
    """
    if cursor is None:
        cursor = file == CURSOR_FILE
    try:
        data: object = json.loads(content)
    except ValueError as e:
        return [], [f"{file} is not JSON, so none of its hooks runs: {e}"]
    if not isinstance(data, dict) or data.get("disableAllHooks") is True or not isinstance(data.get("hooks"), dict):
        return [], []
    supported: tuple[str, ...] = CURSOR_EVENTS if cursor else CLAUDE_EVENTS
    hooks: list[Hook] = []
    problems: list[str] = []
    for event, listed in data["hooks"].items():
        if event not in supported:
            problems.append(f"{event} hooks are not supported, so the ones in {file} do not run")
            continue
        for matcher, entry in _entries(listed, grouped=not cursor):
            problem: str | None = _problem(entry, matcher)
            if problem:
                problems.append(f"a {event} hook does not run: {problem}")
                continue
            closed: bool = entry.get("failClosed") is True
            hooks.append(Hook(event, matcher, entry["command"], _timeout(entry.get("timeout")), closed, plugin_root))
    return hooks, problems


def _entries(listed: object, *, grouped: bool) -> Iterator[tuple[str, Any]]:
    """Each hook of an event with its matcher. Claude Code keeps hooks in groups with one matcher, Cursor in a list."""
    for item in listed if isinstance(listed, list) else []:
        matcher: str = str(item.get("matcher") or "") if isinstance(item, dict) else ""
        if not grouped:
            yield matcher, item
            continue
        entries: object = item.get("hooks") if isinstance(item, dict) else None
        for entry in entries if isinstance(entries, list) else []:
            yield matcher, entry


def _problem(entry: object, matcher: str) -> str | None:
    if not isinstance(entry, dict) or entry.get("type", "command") != "command":
        return "only hooks of type command are supported"
    if not isinstance(entry.get("command"), str):
        return "it has no command"
    for key in ("if", "args"):
        if key in entry:
            return f'its "{key}" is not supported'
    try:
        re.compile(matcher)
    except re.error as e:
        return None if matcher == "*" else f'its matcher "{matcher}" is not a regular expression: {e}'
    return None


def _timeout(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return HOOK_TIMEOUT_SECONDS
    return min(max(float(value), 1.0), MAX_TIMEOUT_SECONDS)


class ProjectHooks:
    """Runs a project's hooks. Read once, before the agent starts, so an agent cannot switch them off.

    ``read`` reads a file of the repository: Cursor's ``beforeReadFile`` is given what the agent would see.
    """

    def __init__(
        self,
        hooks: Sequence[Hook],
        run: RunCommand,
        read: ReadFile,
        session: str,
        note: Callable[[str], None] | None = None,
    ) -> None:
        self._hooks = tuple(hooks)
        self._events: frozenset[str] = frozenset(hook.event for hook in hooks)
        self._run = run
        self._read = read
        self._session = session
        self._note = note
        self._root: str | None = None

    def session_start(self) -> str:
        """Run the hooks for the start of a session. Returns a section for the agent's input, or nothing."""
        said: str = self._fire(
            [
                _Event("SessionStart", "startup", {"source": "startup"}),
                _Event("sessionStart", "", {"is_background_agent": True, "composer_mode": "agent"}),
            ]
        ).text
        return f"\n## From the project's hooks\n\n{said}\n" if said else ""

    def around(self, tools: Sequence[AgentTool]) -> list[AgentTool]:
        """``tools``, each with the hooks run before and after it."""
        if self._events <= set(_START_EVENTS):
            return list(tools)
        return [self._hooked(tool) for tool in tools]

    def _hooked(self, tool: AgentTool) -> AgentTool:
        signature: inspect.Signature = inspect.signature(tool)

        @functools.wraps(tool)
        def hooked(*args: object, **kwargs: object) -> object:
            bound: inspect.BoundArguments = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            call: Mapping[str, Any] = bound.arguments
            before: _Verdict = self._fire(self._before(tool.__name__, call))
            if before.blocked:
                return f"error: a hook of the project refused this call: {before.text or 'it gave no reason'}"
            started: float = time.monotonic()
            answer: object = tool(*args, **kwargs)
            if str(answer).startswith("error: "):  # the tool did not run: that is another event, which is not sent
                return _joined(answer, before.text)
            took: int = round((time.monotonic() - started) * 1000)
            return _joined(answer, before.text, self._fire(self._after(tool.__name__, call, answer, took)).text)

        return hooked

    # ---- a call as each tool would tell it ----

    def _before(self, tool: str, args: Mapping[str, Any]) -> Iterator[_Event]:
        if claude := self._as_claude(tool, args):
            yield _Event("PreToolUse", claude[0], {"tool_name": claude[0], "tool_input": claude[1]})
        if cursor := self._as_cursor(tool, args):
            yield _Event("preToolUse", cursor[0], {"tool_name": cursor[0], "tool_input": cursor[1]})
        if tool == "run":
            yield _Event("beforeShellExecution", args["command"], {"command": args["command"], "sandbox": True})
        if tool == "read_file" and "beforeReadFile" in self._events:
            try:
                content: str = self._read(args["path"]).decode("utf-8", "replace")
            except FactoryError:  # no such file: the tool says so itself
                return
            file: str = self._absolute(args["path"])
            yield _Event("beforeReadFile", "Read", {"file_path": file, "content": content, "attachments": []})

    def _after(self, tool: str, args: Mapping[str, Any], answer: object, took: int) -> Iterator[_Event]:
        if claude := self._as_claude(tool, args):
            fields: dict[str, Any] = {"tool_name": claude[0], "tool_input": claude[1], "tool_response": answer}
            yield _Event("PostToolUse", claude[0], fields)
        if cursor := self._as_cursor(tool, args):
            told: dict[str, Any] = {"tool_output": json.dumps(answer), "duration": took}
            yield _Event("postToolUse", cursor[0], {"tool_name": cursor[0], "tool_input": cursor[1], **told})
        if tool == "run":
            ran: dict[str, Any] = {"command": args["command"], "output": answer, "duration": took, "sandbox": True}
            yield _Event("afterShellExecution", args["command"], ran)
        if tool in ("write_file", "edit_file"):
            old, new = ("", args["content"]) if tool == "write_file" else (args["old_text"], args["new_text"])
            edits: list[dict[str, str]] = [{"old_string": old, "new_string": new}]
            yield _Event("afterFileEdit", "Write", {"file_path": self._absolute(args["path"]), "edits": edits})

    def _as_claude(self, tool: str, args: Mapping[str, Any]) -> tuple[str, dict[str, Any]] | None:
        """The call as Claude Code would make it, or None for a tool with nothing like it there."""
        match tool:
            case "run":
                return "Bash", {"command": args["command"]}
            case "delete_file":  # there a file is deleted with a command, so a hook that guards commands sees it
                return "Bash", {"command": f"rm -- {self._absolute(args['path'])}"}
            case "write_file":
                return "Write", {"file_path": self._absolute(args["path"]), "content": args["content"]}
            case "edit_file":
                return "Edit", self._edit(args)
            case "read_file":
                first, last = args["start_line"], args["end_line"]
                span: dict[str, Any] = {"offset": first, "limit": max(0, last - first + 1)}
                return "Read", {"file_path": self._absolute(args["path"]), **span}
            case "search":
                return "Grep", {"pattern": args["pattern"], "path": self._absolute(args["path"])}
            case "list_files":
                return "LS", {"path": self._absolute(args["path"])}
            case _:
                return None

    def _as_cursor(self, tool: str, args: Mapping[str, Any]) -> tuple[str, dict[str, Any]] | None:
        """The call as Cursor would make it: it has a tool to delete a file, and one to write and to edit."""
        match tool:
            case "run":
                return "Shell", {"command": args["command"], "working_directory": self._cwd()}
            case "delete_file":
                return "Delete", {"file_path": self._absolute(args["path"])}
            case "edit_file":
                return "Write", self._edit(args)
            case "list_files":
                return None
            case _:
                return self._as_claude(tool, args)

    def _edit(self, args: Mapping[str, Any]) -> dict[str, Any]:
        file: str = self._absolute(args["path"])
        return {"file_path": file, "old_string": args["old_text"], "new_string": args["new_text"]}

    def _absolute(self, path: str) -> str:
        root: str = self._cwd()
        return root if path == "." else f"{root}/{path.removeprefix('./')}"

    def _cwd(self) -> str:
        """Where the repository is in the sandbox: both tools' paths are absolute, and hooks count on it."""
        if self._root is None:
            self._root = self._run(["pwd"], HOOK_TIMEOUT_SECONDS).output.strip()
        return self._root

    # ---- running them ----

    def _fire(self, events: Iterable[_Event]) -> _Verdict:
        """Run the hooks of each event that match it, in order. One that refuses a call ends it."""
        said: list[str] = []
        for event in events:
            for hook in self._hooks:
                if hook.event != event.name or not hook.matches(event.subject):
                    continue
                verdict: _Verdict = self._run_hook(hook, event.fields)
                if verdict.blocked and event.name in _BEFORE_EVENTS:
                    self._tell(f"{event.name} hook refused {event.subject[:100]}: {verdict.text[:200]}")
                    return verdict
                if verdict.text:
                    said.append(verdict.text)
        return _Verdict(text="\n".join(said))

    def _run_hook(self, hook: Hook, fields: Mapping[str, Any]) -> _Verdict:
        try:
            event: str = json.dumps({**self._common(hook), **fields})
            start: str = hook.plugin_root if hook.is_cursor and hook.plugin_root else "."
            pieces: list[str] = [event[at : at + _ARG_CHARS] for at in range(0, len(event), _ARG_CHARS)]
            done: CommandOutput = self._run(
                ["sh", "-c", _SCRIPT, "sh", hook.command, hook.plugin_root, start, *pieces], hook.timeout
            )
        except FactoryError as e:
            return self._failed(hook, f"could not run: {e}")
        output: str = done.output.strip()[-MAX_HOOK_CHARS:]
        if done.exit_code == _BLOCK:
            return _Verdict(True, output)
        if done.exit_code != 0:
            how: str = "ran out of time" if done.timed_out else f"failed with exit code {done.exit_code}"
            return self._failed(hook, f"{how}: {output[-200:]}")
        try:
            answer: object = json.loads(done.output)
        except ValueError:
            answer = None
        if isinstance(answer, dict):
            return _from_json(answer)
        if hook.event in _CURSOR_BEFORE and output:  # Cursor refuses a call when it cannot read the answer
            return _Verdict(True, f"the hook's answer is not the JSON it should be: {output[:200]}")
        if hook.fail_closed and not output:
            return self._failed(hook, "gave no answer")
        return _Verdict(text=output if hook.event == "SessionStart" else "")

    def _common(self, hook: Hook) -> dict[str, Any]:
        """The fields every event has."""
        root: str = self._cwd()
        common: dict[str, Any] = {"session_id": self._session, "cwd": root, "hook_event_name": hook.event}
        if hook.is_cursor:
            common |= {"conversation_id": self._session, "generation_id": self._session, "workspace_roots": [root]}
            common |= {"user_email": None, "transcript_path": None}
        return common

    def _failed(self, hook: Hook, how: str) -> _Verdict:
        closed: bool = hook.fail_closed and hook.event in _BEFORE_EVENTS
        self._tell(f"{hook.event} hook {how}" + ("" if closed else " (the run went on)"))
        return _Verdict(closed, f"the hook {how}" if closed else "")

    def _tell(self, text: str) -> None:
        if self._note:
            self._note(text)


def _from_json(answer: Mapping[str, Any]) -> _Verdict:
    """Either tool's answer: Claude Code nests a decision, Cursor does not and takes both."""
    found: object = answer.get("hookSpecificOutput")
    specific: Mapping[str, Any] = found if isinstance(found, dict) else {}
    if specific.get("permissionDecision") in ("deny", "ask"):  # there is no person to ask in the middle of a run
        return _Verdict(True, str(specific.get("permissionDecisionReason") or ""))
    if answer.get("permission") in ("deny", "ask"):
        return _Verdict(True, str(answer.get("agent_message") or answer.get("user_message") or ""))
    if answer.get("decision") == "block":
        return _Verdict(True, str(answer.get("reason") or ""))
    return _Verdict(
        text=str(specific.get("additionalContext") or answer.get("additional_context") or "")[:MAX_HOOK_CHARS]
    )


def _joined(answer: object, *said: str) -> object:
    more: str = "\n".join(text for text in said if text)
    return f"{answer}\n\nFrom the project's hooks:\n{more}" if more else answer
