"""The tools a run gets for a workspace: a copy of the project's files, where it reads, changes and tests.

An agent whose ``agent.yaml`` says ``workspace: read`` gets the tools that look and run commands; ``write`` also gets
the ones that change files. They are plain functions over a ``WorkspaceAccess``: the worker passes the job's workspace,
which sends each call to the sandbox, and a test passes anything with the same methods. The model never sees a path
outside the workspace and the tools never run anything themselves.

A tool does not raise for what goes wrong in the workspace (no such file, a command that fails): it answers with the
reason, as text, so the model can read it and try something else. Every answer is cut to a size a model can read.
"""

import functools
from collections.abc import Callable
from typing import Final, Protocol

from mfactory_agents.runner import AgentTool
from mfactory_core.errors import FactoryError

MAX_RESULT_CHARS: Final = 20_000
"""The most one tool answer holds. More is cut, and the answer says so."""
MAX_FILE_LINES: Final = 400
"""The most lines ``read_file`` gives at once: the model asks for the next range."""
MAX_MATCHES: Final = 100


class CommandOutput(Protocol):
    """What a command left: how it ended, and the end of what it wrote."""

    @property
    def exit_code(self) -> int | None:
        """None when the command ran out of time and was killed."""
        ...

    @property
    def timed_out(self) -> bool: ...

    @property
    def output(self) -> str: ...

    @property
    def truncated(self) -> bool: ...


class WorkspaceAccess(Protocol):
    """The workspace as the tools use it. Paths are relative to the repository's root."""

    def read(self, path: str) -> bytes: ...

    def write(self, path: str, data: bytes) -> None: ...

    def delete(self, path: str) -> None: ...

    def run(self, command: str | list[str]) -> CommandOutput: ...

    def diff(self) -> str:
        """What has changed since the workspace was made, as a unified diff."""
        ...


READ_ONLY_TOOLS: Final = frozenset({"list_files", "read_file", "search", "diff"})
"""The workspace tools that change nothing."""
READING_ACCESS_TOOLS: Final = ("list_files", "read_file", "search", "run", "diff")
"""What an agent with ``workspace: read`` is given: ``run`` can change its copy of the files."""
WRITING_ACCESS_TOOLS: Final = (*READING_ACCESS_TOOLS, "write_file", "edit_file", "delete_file")
"""What one with ``workspace: write`` is given."""


def workspace_tools(workspace: WorkspaceAccess, *, writable: bool) -> list[AgentTool]:
    """The tools for ``workspace``. With ``writable`` the ones that change files too."""

    def list_files(path: str = ".") -> str:
        """List what is directly inside a folder of the repository. ``path`` is relative to the repository's root
        ("." is the root). Folders end with a slash. Use it to find your way; use ``search`` to find a name."""
        done: CommandOutput = workspace.run(["ls", "-1Ap", "--", path])
        return cut(done.output) if done.exit_code == 0 else _failed(done)

    def read_file(path: str, start_line: int = 1, end_line: int = 200) -> str:
        """Read lines ``start_line`` to ``end_line`` (counting from 1, both included) of a text file. Each line is
        numbered. At most 400 lines are given at once: ask for the next range to read on."""
        data: bytes = workspace.read(path)
        if b"\0" in data[:8000]:
            return f"{path} is a binary file of {len(data)} bytes"
        lines: list[str] = data.decode("utf-8", "replace").splitlines()
        first: int = max(1, start_line)
        last: int = min(end_line, first + MAX_FILE_LINES - 1, len(lines))
        if first > len(lines):
            return f"{path} has {len(lines)} lines: nothing from line {first}"
        body: str = "\n".join(f"{number}\t{lines[number - 1]}" for number in range(first, last + 1))
        more: str = f"\n(lines {last + 1} to {len(lines)} are not shown)" if last < len(lines) else ""
        return cut(f"{path}, lines {first} to {last} of {len(lines)}:\n{body}{more}")

    def search(pattern: str, path: str = ".") -> str:
        """Search the text files under ``path`` for lines that match a regular expression (grep -E). Gives
        ``file:line:text``, at most 100 matches. Folders named .git and node_modules are not searched."""
        done: CommandOutput = workspace.run(
            ["grep", "-rnIE", "--exclude-dir=.git", "--exclude-dir=node_modules", "-m", "20", "-e", pattern, "--", path]
        )
        if done.exit_code == 1 and not done.output.strip():
            return "no matches"
        if done.exit_code not in (0, 1):
            return _failed(done)
        matches: list[str] = done.output.splitlines()
        shown: str = "\n".join(matches[:MAX_MATCHES])
        if len(matches) > MAX_MATCHES:
            shown += f"\n({len(matches) - MAX_MATCHES} more matches are not shown)"
        return cut(shown)

    def run(command: str) -> str:
        """Run a shell command in the repository's root folder, such as the project's tests or a build, and get its
        exit code and the end of what it printed. The command has no standard input and is stopped when it runs too
        long. Nothing you install or leave outside the repository's files is kept in the change."""
        done: CommandOutput = workspace.run(command)
        return _failed(done) if done.timed_out else cut(f"exit code {done.exit_code}\n{done.output}", keep_end=True)

    def diff() -> str:
        """Show what you have changed so far, as a unified diff. Check it before you finish."""
        return cut(workspace.diff() or "no changes yet")

    tools: list[AgentTool] = [list_files, read_file, search, run, diff]
    if writable:

        def write_file(path: str, content: str) -> str:
            """Create a file with this content, or replace the whole file if it exists. The folders above it are
            made. For a small change to an existing file, use ``edit_file``."""
            workspace.write(path, content.encode())
            return f"wrote {path}: {len(content.splitlines())} lines"

        def edit_file(path: str, old_text: str, new_text: str) -> str:
            """Replace one piece of a file's text with another. ``old_text`` must be in the file exactly once, with
            the same spaces and line breaks: include enough lines around it to be sure of that."""
            try:
                text: str = workspace.read(path).decode("utf-8")
            except UnicodeDecodeError:
                return f"{path} is not a text file"
            found: int = text.count(old_text) if old_text else 0
            if found != 1:
                if not old_text:
                    return "old_text is empty: give the text to replace"
                return (
                    f"old_text was not found in {path}: read the file again for its exact text"
                    if found == 0
                    else f"old_text is in {path} {found} times: include more lines around it so it is there once"
                )
            workspace.write(path, text.replace(old_text, new_text, 1).encode())
            return f"edited {path}"

        def delete_file(path: str) -> str:
            """Delete a file of the repository."""
            workspace.delete(path)
            return f"deleted {path}"

        tools += [write_file, edit_file, delete_file]
    return [_answering(tool) for tool in tools]


def _answering(tool: Callable[..., str]) -> AgentTool:
    """``tool`` that answers a failure in the workspace with its reason, as text, instead of raising."""

    @functools.wraps(tool)
    def answering(*args: object, **kwargs: object) -> str:
        try:
            return tool(*args, **kwargs)
        except FactoryError as e:
            return f"error: {e}"

    return answering


def _failed(done: CommandOutput) -> str:
    how: str = "ran out of time and was stopped" if done.timed_out else f"exit code {done.exit_code}"
    return cut(f"{how}\n{done.output}", keep_end=True)


def cut(text: str, *, keep_end: bool = False) -> str:
    """``text`` as it is, or its start (or with ``keep_end`` its end) when it is longer than a model should read."""
    if len(text) <= MAX_RESULT_CHARS:
        return text
    left: int = len(text) - MAX_RESULT_CHARS
    if keep_end:
        return f"(the first {left} characters are not shown)\n{text[left:]}"
    return f"{text[:MAX_RESULT_CHARS]}\n(the last {left} characters are not shown)"
