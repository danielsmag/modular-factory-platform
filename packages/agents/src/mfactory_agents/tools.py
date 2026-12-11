"""An agent's tools: typed Python functions with a docstring in the folder's ``tools.py``.

Two things happen with that file, and they are kept apart on purpose. ``function_defs`` and
``tool_problems`` only *read* it with ``ast``, so the API can list an agent's tools and report a missing
one without running anything. ``load_tool_functions`` *imports* it, which runs the developer's code, and
only the CLI's runner calls it.
"""

import ast
import importlib.util
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from mfactory_agents.model import AgentError


def function_defs(source: str) -> dict[str, ast.FunctionDef]:
    """The top-level ``def`` functions of ``source``, by name. Raises SyntaxError. Never runs the code."""
    return {node.name: node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)}


def tool_problems(names: Iterable[str], source: str, label: str) -> list[str]:
    """What keeps the named tools from working: a missing function, no docstring, an untyped parameter.

    Only the named functions are checked, so a helper in the same file needs neither.
    """
    wanted: list[str] = list(dict.fromkeys(names))
    if not wanted:
        return []
    if not source.strip():
        return [f"{label}: is missing or empty, but the agent lists tools: {', '.join(wanted)}"]
    try:
        found: dict[str, ast.FunctionDef] = function_defs(source)
    except SyntaxError as e:
        return [f"{label} (line {e.lineno}): {e.msg}"]
    problems: list[str] = []
    for name in wanted:
        node: ast.FunctionDef | None = found.get(name)
        if node is None:
            problems.append(
                f'{label}: tool "{name}" is not a function defined there. Functions: {", ".join(found) or "none"}'
            )
            continue
        if not ast.get_docstring(node):
            problems.append(
                f'{label} (line {node.lineno}): tool "{name}" needs a docstring. The model reads it to choose the tool'
            )
        untyped: list[str] = [
            arg.arg
            for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
            if arg.annotation is None
        ]
        if untyped:
            problems.append(f'{label} (line {node.lineno}): tool "{name}" needs a type for {", ".join(untyped)}')
    return problems


def load_tool_functions(path: Path, names: Sequence[str]) -> list[Callable[..., object]]:
    """Import ``path`` and return the named functions.

    This runs the developer's code in this process. Only the CLI's runner calls it; the API never does.
    """
    module_spec = importlib.util.spec_from_file_location(f"mfactory_agent_tools_{path.parent.name}", path)
    if module_spec is None or module_spec.loader is None:
        raise AgentError(f"{path}: cannot be imported")
    module = importlib.util.module_from_spec(module_spec)
    try:
        module_spec.loader.exec_module(module)
    except Exception as e:  # the developer's module can raise anything; say which file did
        raise AgentError(f"{path}: could not be imported: {type(e).__name__}: {e}") from e
    return [getattr(module, name) for name in names]
