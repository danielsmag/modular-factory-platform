"""An agent picks which sub jobs a ``jobs`` step opens: what it is told, and how its answer is read.

The step names the agent's step under ``choose``, and lists every sub job there can be under ``open``. The agent only
names entries of that list: an issue's text can sway what it picks, never add a team or a pipe. An entry with
``always: true`` is opened whatever it picks, and without a pick that can be read every entry is.
"""

import re
from collections.abc import Collection, Iterable
from typing import Any, Final

from mfactory_core.jobs.inputs import latest_files
from mfactory_core.jobs.model import JOBS_STEP, HistoryEntry, Job, JobFile
from mfactory_core.pipes.model import Pipeline, Step, entry_name

_OPEN_LINE: Final = re.compile(r"^OPEN:(.*)$")
_NONE: Final = "none"


def chosen_by(pipeline: Pipeline, step: str) -> Step | None:
    """The ``jobs`` step whose sub jobs the agent at ``step`` picks, or None."""
    return next(
        (s for s in pipeline.steps.values() if s.type == JOBS_STEP and s.enabled and s.options.get("choose") == step),
        None,
    )


def offer(pipeline: Pipeline, step: str) -> str:
    """What the agent at ``step`` is told about the sub jobs it picks from, "" when it picks none."""
    jobs: Step | None = chosen_by(pipeline, step)
    if jobs is None:
        return ""
    entries: list[dict[str, Any]] = jobs.options["open"]
    parts: list[str] = [
        "## The sub jobs to pick from",
        "Say which of these this job needs. Each goes to another team, and this job waits for all that are opened.",
        "\n".join(f"- `{entry_name(e)}`: {e['title']}. Needed when: {e['when']}" for e in entries if "when" in e),
    ]
    if always := [e["title"] for e in entries if e.get("always")]:
        parts.append(f"Opened in any case, so not for you to pick: {', '.join(always)}.")
    parts.append(
        "Before the last line of your answer, write one line with the names you pick, such as "
        "`OPEN: name, other-name`, or `OPEN: none`. Use only the names above."
    )
    return "\n\n".join(parts)


def read_pick(text: str, jobs: Step) -> Collection[str] | None:
    """The names on the last ``OPEN:`` line of ``text``. None when there is no such line, or when it has a name that
    is not an entry of ``jobs``."""
    lines = (_OPEN_LINE.match(line.strip().strip("*_`").strip()) for line in text.splitlines())
    found: list[str] = [match.group(1) for match in lines if match]
    if not found:
        return None
    names: list[str] = [name.strip().strip("*_`").strip() for name in found[-1].split(",")]
    if names == [_NONE]:
        return ()
    known: set[str] = {entry_name(entry) for entry in jobs.options["open"]} - {""}
    return names if set(names) <= known else None


def picked(job: Job, jobs: Step, files: Iterable[JobFile]) -> list[dict[str, Any]]:
    """The entries of the ``jobs`` step to open for ``job``, in the pipe's order."""
    entries: list[dict[str, Any]] = jobs.options["open"]
    chooser: str | None = jobs.options.get("choose")
    if chooser is None:
        return entries
    move: HistoryEntry | None = next((h for h in reversed(job.history) if h.step == chooser), None)
    file: JobFile | None = next((f for f in latest_files(files) if f.name == f"{chooser}.md"), None)
    # A file older than the step's last move is an earlier visit's: this time the step wrote nothing.
    if move is None or move.skipped or file is None or file.at < move.at:
        return entries
    names: Collection[str] | None = read_pick(file.body, jobs)
    return entries if names is None else [e for e in entries if e.get("always") or entry_name(e) in names]
