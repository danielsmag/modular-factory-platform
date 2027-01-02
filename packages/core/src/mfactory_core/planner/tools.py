"""The tools the planner is given for a run: plain functions, which it calls as the person who asked."""

import functools
import json
from collections.abc import Callable
from typing import Any

from mfactory_core.errors import FactoryError
from mfactory_core.reads import FactoryReads, quoted


def reading_tools(reads: FactoryReads) -> list[Callable[..., str]]:
    """What the planner may look at: everything the MCP tools read, for one viewer."""
    return [
        as_tool(read)
        for read in (
            reads.list_projects,
            reads.list_pipes,
            reads.show_pipe,
            reads.read_project_file,
            reads.list_jobs,
            reads.job_status,
            reads.read_job_file,
            reads.list_runs,
            reads.read_run,
            reads.list_desks,
            reads.list_connections,
            reads.list_policies,
        )
    ]


def as_tool(function: Callable[..., Any]) -> Callable[..., str]:
    """``function`` as a model calls it. What it gives is fenced whole as data, since titles, reasons and file names in
    it were written by others too. What it refuses is told to the model, which a raised error would stop."""

    @functools.wraps(function)
    def tool(*args: Any, **kwargs: Any) -> str:
        try:
            found: Any = function(*args, **kwargs)
        except FactoryError as e:
            return f"Error: {e}"
        text: str = found if isinstance(found, str) else json.dumps(found, ensure_ascii=False, default=str)
        return quoted(f"What {function.__name__} found", text)

    return tool
