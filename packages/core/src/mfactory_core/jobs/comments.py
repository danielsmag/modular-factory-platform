"""The comments the platform writes on a job's issue or ticket: when the job waits for a person, and when it ends.

``due`` decides, from the job a save stores and the job's files, whether a comment is owed and what it says. The
store keeps it in the outbox in the same transaction as the move, so a move is never saved without its comment and
a comment never describes a move that was not saved. The scheduler writes it (``render`` adds the link and the
marker, which the text built here leaves out) and marks it sent.

The text is built from a pipe's ``ask`` and a step's file, which an agent wrote after reading an issue, so its
``@`` mentions are made inert: that text cannot make a comment notify someone. A question does mention the people who
may answer it, whom the platform's database names (``render``). The file is shown whole, between two rules
and not as a quotation (GitHub greys those out), so it can be read and answered on the issue; only a file near
GitHub's limit for a comment is cut.

Jira has no comment that hides a line, so on a ticket the marker is a last line people can see (``shown_marker``,
``hidden_marker``).

A step for the author is answered by the author's reply. A step for a maintainer is answered by a reply that starts
with ``/mfactory`` and goes on in their own words (``addressed``). With sign-in on, the scheduler answers only members
of the project's team, and says so in the question (``answered_by``). Without it, the writer has to be someone who can
push to the repository, or on a Jira ticket anyone who can comment on it.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Final

from mfactory_core.jobs.engine import outcomes, waits_for_author, waits_for_maintainer
from mfactory_core.jobs.inputs import latest_files, without_proposal
from mfactory_core.jobs.model import (
    STOP,
    HistoryEntry,
    IssueRef,
    IssueSource,
    Job,
    JobFile,
    Outgoing,
    job_key,
)
from mfactory_core.jobs.proposals import proposed
from mfactory_core.pipes.model import Pipeline, Step
from mfactory_core.pipes.resolve import pipeline_from_declaration

NOTE_PREFIX: Final = "could not comment on "
"""Starts the job's ``note`` while its comment cannot be written, so the page says why. The tracker comes next."""
TRACKERS: Final[Mapping[IssueSource, str]] = {"github": "GitHub", "jira": "Jira"}
MAX_SHOWN: Final[Mapping[IssueSource, int]] = {"github": 60_000, "jira": 30_000}
"""GitHub allows 65,536 characters in a comment and Jira usually 32,767; a step's file is cut only past this, leaving
room for the rest."""
_WHO_ANSWERS: Final[Mapping[IssueSource, str]] = {
    "github": "Only someone who can push to the repository answers this way.",
    "jira": "Anyone who can comment on this ticket can answer this way.",
}
_ON_THE_PAGE: Final = (
    "What the agents wrote is only on the job's page: they used other systems, and this issue is public."
)
_MENTION: Final = re.compile(r"@(?=[A-Za-z0-9])")
_ADDRESSED: Final = re.compile(r"/mfactory(?![\w/-])[\s:,]*", re.IGNORECASE)
_DECIDED: Final[dict[str, str]] = {"APPROVE": "Approved", "REJECT": "Rejected", STOP: "Stopped"}
_ENDED: Final[dict[str, str]] = {"done": "is done", "rejected": "was rejected", "failed": "failed"}
_MARKER: Final = re.compile(r"<!-- mfactory (?:job \d+ v\d+ [0-9a-f]+|read \d+|which-project|not-a-user) -->")
_READ: Final = re.compile(r"<!-- mfactory read (\d+) -->")
_HIDDEN_LINE: Final = re.compile(r"<!-- (mfactory (?:(?:job|read) .*|which-project|not-a-user)) -->\s*\Z")
_SHOWN_LINE: Final = re.compile(
    r"^(mfactory (?:job \d+ v\d+ \w+|read \d+|which-project|not-a-user))\s*\Z", re.MULTILINE
)
WHICH_PROJECT: Final = "<!-- mfactory which-project -->"
"""The marker of the comment that asks which project a Jira ticket is for, before it has a job."""
NOT_A_USER: Final = "<!-- mfactory not-a-user -->"
"""The marker of the comment that says why an issue did not become a job: who opened it (``[issues] authors``)."""


def answered_by(body: str, source: IssueSource, who: str) -> str:
    """A question with ``who`` in the place of the sentence that says who the tracker lets answer."""
    return body.replace(_WHO_ANSWERS[source], who)


def choices(job: Job, pipeline: Pipeline) -> dict[str, str]:
    """The outcomes a maintainer's reply can give the job's step now, each with the step it leads to: the step's own
    edges."""
    step: Step | None = pipeline.steps.get(job.step)
    return {o: step.on[o].to for o in outcomes(job, pipeline) if o in step.on} if step is not None else {}


def addressed(body: str) -> str | None:
    """What a reply that starts with ``/mfactory`` says after it, which may be nothing. None for any other reply."""
    found: re.Match[str] | None = _ADDRESSED.match(body.strip())
    return None if found is None else body.strip()[found.end() :].strip()


def outcome_named(text: str, takes: Iterable[str]) -> str | None:
    """The outcome of ``takes`` whose name is all that ``text`` says (case ignored): that needs no reading."""
    word: str = text.strip().strip(".!").lower()
    return next((outcome for outcome in takes if outcome.lower() == word), None)


def reply_to(comment_id: int, text: str) -> str:
    """A comment that says how the reply ``comment_id`` was read. Its marker keeps that reply from being read again."""
    return f"{inert(text)}\n\n<!-- mfactory read {comment_id} -->"


def was_read(body: str) -> int | None:
    """The id of the reply this comment of the platform's answers (``reply_to``), or None."""
    lines: list[str] = body.strip().splitlines()
    found: re.Match[str] | None = _READ.fullmatch(lines[-1].strip()) if lines else None
    return int(found[1]) if found else None


def due(job: Job, files: Iterable[JobFile]) -> tuple[str, str] | None:
    """The ``(kind, text)`` of the comment this job owes its issue now, or None.

    A job made from an issue owes one when it is at a human step (``ask``) and when it has ended. ``files`` are
    every file of the job, the ones written by this move included.
    """
    if job.issue is None:
        return None
    if job.status == "waiting":
        return "ask", _waiting(job, job.issue, list(files))
    if not job.open:
        return job.status, _ended(job, job.issue, list(files))
    return None


def _waiting(job: Job, issue: IssueRef, files: list[JobFile]) -> str:
    pipeline: Pipeline = pipeline_from_declaration(job.pipe, job.pipe_declaration, f"job {job.id}")
    step: Step | None = pipeline.steps.get(job.step)
    options = step.options if step is not None else {}
    fallback: str = f"does {job.step} by hand" if step is not None and step.type != "human" else "needs a person"
    parts: list[str] = [f"**{job.key}: {options.get('ask') or fallback}**"]
    last: HistoryEntry | None = job.history[-1] if job.history else None
    # The last move a person or an agent made: a step that is switched off is passed through, not decided.
    moved: HistoryEntry | None = next((h for h in reversed(job.history) if not h.skipped), None)
    if moved is not None and moved.is_decision:
        parts.append(_decided(moved))
    private: bool = _is_private(job, issue)
    if last is not None and last.reason and not private:
        parts.append(f"Why: {inert(last.reason)}")
    if job.note and not private:  # a worker gave the step to a person, and says why
        parts.append(inert(job.note))
    shown: JobFile | None = next((f for f in latest_files(files) if f.name == options.get("shows")), None)
    if private:
        parts.append(_ON_THE_PAGE)
    elif shown is not None and shown.body.strip():
        parts.append(_shown(without_proposal(shown.body), issue.source))
    # Only how many: an issue can be public, and the names of teams and projects are not.
    if count := len(proposed(job, pipeline, files)):
        jobs: str = "1 sub job" if count == 1 else f"{count} sub jobs"
        parts.append(f"Approving it also opens {jobs} for other teams: see the job's page.")
    here: str = "ticket" if issue.source == "jira" else "issue"
    if step is not None and waits_for_author(step):
        ends: str = "Moving the ticket to a done status" if issue.source == "jira" else "Closing the issue"
        closing: str = f" {ends} rejects the job." if "REJECT" in step.on else ""
        # On GitHub the author is the one who opened the issue; in Jira people call them the reporter.
        parts.append(f"Reply on this {here} to answer{', as its reporter' if issue.source == 'jira' else ''}.{closing}")
    elif step is not None and waits_for_maintainer(step):
        names: str = ", ".join(o.lower() for o in choices(job, pipeline))
        parts.append(
            f"Answer on the job's page, or reply on this {here} with `/mfactory` and what you want, in your own words "
            f"and language. The job can take: {names}. {_WHO_ANSWERS[issue.source]}"
        )
    else:
        parts.append("Answer on the job's page.")
    return "\n\n".join(parts)


def _ended(job: Job, issue: IssueRef, files: list[JobFile]) -> str:
    parts: list[str] = [f"**{job.key} {_ENDED[job.status]}.**"]
    if job.decisions:
        parts.append(_decided(job.decisions[-1]))
    last: HistoryEntry | None = next((h for h in reversed(job.history) if not h.skipped), None)
    if _is_private(job, issue):
        parts.append(_ON_THE_PAGE)
    elif last is not None:
        if last.reason:
            parts.append(f"Why: {inert(last.reason)}")
        written: JobFile | None = next((f for f in latest_files(files) if f.name == f"{last.step}.md"), None)
        if written is not None and written.body.strip():
            parts.append(_shown(without_proposal(written.body), issue.source))
    return "\n\n".join(parts)


def _is_private(job: Job, issue: IssueRef) -> bool:
    """A Jira ticket is not public, so only an issue on GitHub is kept clear of what the agents write."""
    return job.private_text and issue.source == "github"


def _decided(entry: HistoryEntry) -> str:
    """Who approved, rejected or stopped the job, in words. Their name is theirs to choose, so it mentions nobody."""
    word: str = _DECIDED[entry.outcome or ""]
    return f"{word} by {inert(entry.by_name or (entry.by or '').partition(':')[2])} at {entry.step}."


def inert(text: str) -> str:
    """``text`` with a zero-width space after each ``@`` that would mention someone."""
    return _MENTION.sub("@​", text)


def _shown(text: str, source: IssueSource) -> str:
    """``text`` between two rules, its mentions inert, cut only if it is near the tracker's limit."""
    most: int = MAX_SHOWN[source]
    body: str = text.strip()
    cut: str = "\n\n… (cut: the whole text is on the job's page)" if len(body) > most else ""
    return f"---\n\n{inert(body[:most].rstrip())}{cut}\n\n---"


def marker(entry: Outgoing) -> str:
    """The hidden line that says this comment was written, so a crash between writing and marking it sent does not
    write it twice. Its token is known only to the platform: nobody else can write a comment that passes for it."""
    return f"<!-- mfactory job {entry.job_id} v{entry.version} {entry.token} -->"


def shown_marker(body: str) -> str:
    """``body`` with its marker, when it has one, as a last line that can be read: for a tracker that hides nothing."""
    return _HIDDEN_LINE.sub(r"\1", body)


def hidden_marker(body: str) -> str:
    """The way back from ``shown_marker``, so the rest of this module reads one kind of comment."""
    return _SHOWN_LINE.sub(r"<!-- \1 -->", body)


def is_ours(body: str) -> bool:
    """True when the comment ends with a marker line, as every comment the platform writes does.

    The marker has to be the last line, unquoted: a reply that quotes the platform's comment has ``> `` in front of it.
    """
    lines: list[str] = body.strip().splitlines()
    return bool(lines) and _MARKER.fullmatch(lines[-1].strip()) is not None


def render(entry: Outgoing, public_url: str, mentions: Sequence[str] = ()) -> str:
    """The text to write: the body, a link to the job's page when ``public_url`` says where it is, and the marker.

    ``mentions`` are GitHub logins to notify. They come from the platform's users, never from an agent's text.
    """
    link: str = ""
    if public_url.startswith(("http://", "https://")):
        link = f"\n\n[Open {job_key(entry.job_id)}]({public_url.rstrip('/')}/#/jobs/{entry.job_id})"
    told: str = "\n\n" + " ".join(f"@{login}" for login in mentions) if mentions else ""
    return f"{entry.body}{link}{told}\n\n{marker(entry)}"
