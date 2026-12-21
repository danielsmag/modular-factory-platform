"""The comments the platform writes on a job's GitHub issue: when the job waits for a person, and when it ends.

``due`` decides, from the job a save stores and the job's files, whether a comment is owed and what it says. The
store keeps it in the outbox in the same transaction as the move, so a move is never saved without its comment and
a comment never describes a move that was not saved. The scheduler writes it (``render`` adds the link and the
marker, which the text built here leaves out) and marks it sent.

The text is built from a pipe's ``ask`` and a step's file, which an agent wrote after reading an issue, so its
``@`` mentions are made inert: a comment cannot be made to notify someone. The file is shown whole, between two rules
and not as a quotation (GitHub greys those out), so it can be read and answered on the issue; only a file near
GitHub's limit for a comment is cut.

A step for the author is answered by the author's reply. A step for a maintainer is answered by a reply whose first
line names one of the step's outcomes, ``/approve``, from someone who can push to the repository (``command``).
"""

import re
from collections.abc import Iterable
from typing import Final

from mfactory_core.jobs.engine import outcomes
from mfactory_core.jobs.inputs import latest_files
from mfactory_core.jobs.model import HistoryEntry, Job, JobFile, Outgoing
from mfactory_core.pipes.model import Pipeline, Step
from mfactory_core.pipes.resolve import pipeline_from_declaration

NOTE_PREFIX: Final = "could not comment on GitHub: "
"""Starts the job's ``note`` while its comment cannot be written, so the page says why."""
MAX_SHOWN: Final = 60_000
"""GitHub allows 65,536 characters in a comment; a step's file is cut only past this, leaving room for the rest."""
_MENTION: Final = re.compile(r"@(?=[A-Za-z0-9])")
_COMMAND: Final = re.compile(r"/([A-Za-z][A-Za-z0-9_-]*)\b")
_ENDED: Final[dict[str, str]] = {"done": "is done", "rejected": "was rejected", "failed": "failed"}
_MARKER: Final = re.compile(r"<!-- mfactory job \d+ v\d+ [0-9a-f]+ -->")


def name_of(project: str, number: int) -> str:
    """A job as people name it: ``hello-world #3``."""
    return f"{project} #{number}"


def waits_for_author(step: Step) -> bool:
    """True when the step's ``who`` includes the author: GitHub knows who wrote a reply, so a reply on the issue can
    answer it. A step for anyone else (a maintainer) is answered on the page."""
    return "author" in _who(step)


def waits_for_maintainer(step: Step) -> bool:
    """True when the step's ``who`` includes a maintainer: someone who can push to the repository answers it, on the
    page or with a ``command`` on the issue."""
    return "maintainer" in _who(step)


def _who(step: Step) -> list[object]:
    who: object = step.options.get("who")
    return [who] if isinstance(who, str) else who if isinstance(who, list) else []


def commands(job: Job, pipeline: Pipeline) -> list[str]:
    """The outcomes a maintainer's reply can give the job's step now: the step's own edges, as ``/approve``."""
    step: Step | None = pipeline.steps.get(job.step)
    return [o for o in outcomes(job, pipeline) if o in step.on] if step is not None else []


def command(body: str, takes: Iterable[str]) -> tuple[str, str] | None:
    """The ``(outcome, text)`` a reply gives when its first line is ``/<outcome>``, one of ``takes`` (case ignored),
    else None. The text is the rest of the first line and the lines after it."""
    first, _, rest = body.strip().partition("\n")
    found: re.Match[str] | None = _COMMAND.match(first.strip())
    if found is None:
        return None
    by_name: dict[str, str] = {outcome.lower(): outcome for outcome in takes}
    outcome: str | None = by_name.get(found.group(1).lower())
    if outcome is None:
        return None
    return outcome, f"{first.strip()[found.end() :].strip()}\n{rest}".strip()


def due(job: Job, files: Iterable[JobFile]) -> tuple[str, str] | None:
    """The ``(kind, text)`` of the comment this job owes its issue now, or None.

    A job made from an issue owes one when it is at a human step (``ask``) and when it has ended. ``files`` are every
    file of the job, the ones written by this move included.
    """
    if job.issue is None:
        return None
    if job.status == "waiting":
        return "ask", _waiting(job, list(files))
    if not job.open:
        return job.status, _ended(job, list(files))
    return None


def _waiting(job: Job, files: list[JobFile]) -> str:
    pipeline: Pipeline = pipeline_from_declaration(job.pipe, job.pipe_declaration, f"job {job.id}")
    step: Step | None = pipeline.steps.get(job.step)
    options = step.options if step is not None else {}
    fallback: str = f"does {job.step} by hand" if step is not None and step.type != "human" else "needs a person"
    parts: list[str] = [f"**{name_of(job.project, job.number)}: {options.get('ask') or fallback}**"]
    last: HistoryEntry | None = job.history[-1] if job.history else None
    if last is not None and last.reason:
        parts.append(f"Why: {inert(last.reason)}")
    shown: JobFile | None = next((f for f in latest_files(files) if f.name == options.get("shows")), None)
    if shown is not None and shown.body.strip():
        parts.append(_shown(shown.body))
    if step is not None and waits_for_author(step):
        closing: str = " Closing the issue rejects the job." if "REJECT" in step.on else ""
        parts.append(f"Reply on this issue to answer.{closing}")
    elif step is not None and waits_for_maintainer(step):
        names: str = ", ".join(f"`/{o.lower()}`" for o in commands(job, pipeline))
        parts.append(
            f"Answer on the job's page, or reply on this issue with {names} on the first line; the lines after it "
            "go with the answer. Only someone who can push to the repository answers this way."
        )
    else:
        parts.append("Answer on the job's page.")
    return "\n\n".join(parts)


def _ended(job: Job, files: list[JobFile]) -> str:
    parts: list[str] = [f"**{name_of(job.project, job.number)} {_ENDED[job.status]}.**"]
    last: HistoryEntry | None = next((h for h in reversed(job.history) if not h.skipped), None)
    if last is not None:
        if last.reason:
            parts.append(f"Why: {inert(last.reason)}")
        written: JobFile | None = next((f for f in latest_files(files) if f.name == f"{last.step}.md"), None)
        if written is not None and written.body.strip():
            parts.append(_shown(written.body))
    return "\n\n".join(parts)


def inert(text: str) -> str:
    """``text`` with a zero-width space after each ``@`` that would mention someone."""
    return _MENTION.sub("@​", text)


def _shown(text: str) -> str:
    """``text`` between two rules, its mentions inert, cut only if it is near GitHub's limit."""
    body: str = text.strip()
    cut: str = "\n\n… (cut: the whole text is on the job's page)" if len(body) > MAX_SHOWN else ""
    return f"---\n\n{inert(body[:MAX_SHOWN].rstrip())}{cut}\n\n---"


def marker(entry: Outgoing) -> str:
    """The hidden line that says this comment was written, so a crash between writing and marking it sent does not
    write it twice. Its token is known only to the platform: nobody else can write a comment that passes for it."""
    return f"<!-- mfactory job {entry.job_id} v{entry.version} {entry.token} -->"


def is_ours(body: str) -> bool:
    """True when the comment ends with a marker line, as every comment the platform writes does.

    The marker has to be the last line, unquoted: a reply that quotes the platform's comment has ``> `` in front of it.
    """
    lines: list[str] = body.strip().splitlines()
    return bool(lines) and _MARKER.fullmatch(lines[-1].strip()) is not None


def render(entry: Outgoing, public_url: str) -> str:
    """The text to write: the body, a link to the job's page when ``public_url`` says where it is, and the marker."""
    link: str = ""
    if public_url.startswith(("http://", "https://")):
        link = f"\n\n[Open {name_of(entry.project, entry.number)}]({public_url.rstrip('/')}/#/jobs/{entry.job_id})"
    return f"{entry.body}{link}\n\n{marker(entry)}"
