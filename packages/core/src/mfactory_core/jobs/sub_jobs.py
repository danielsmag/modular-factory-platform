"""Sub jobs: the pipe one runs when none is named, and what the parent gets back from them."""

from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Final

from mfactory_core.jobs.model import Job, JobFile
from mfactory_core.pipes.model import Edge, Pipeline, Step

RESULTS_FILE: Final = "sub-jobs.md"
"""The parent's file with how each of its sub jobs ended. Later steps read it."""

ONE_ANSWER: Final = Pipeline(
    name="one-answer",
    description="A person does the work and says how it ended. No agent runs.",
    file="built-in",
    start="answer",
    escalate_to="answer",
    steps={
        "answer": Step(
            name="answer",
            type="human",
            on={"DONE": Edge("done"), "REJECT": Edge("rejected")},
            options={"who": "maintainer", "ask": "do what the job asks, then say how it went"},
        )
    },
)
"""Not among a project's pipes: a sub job runs it when it names no pipe."""


def last_text(job: Job, files: Iterable[JobFile]) -> str:
    """The newest text a step of the job ended with, "" for none. A build's ``diff.md``, say, is no answer."""
    written: list[JobFile] = [file for file in files if file.name == f"{file.step}.md"]
    return max(written, key=lambda file: file.at).body.strip() if written else ""


def results(step: str, sub_jobs: Sequence[tuple[Job, Sequence[JobFile]]], at: datetime) -> JobFile:
    """The parent's ``RESULTS_FILE``, written while it is at ``step``. It has every sub job, not only the last ones
    waited for: a step is given the newest file of a name, so the earlier results would be lost."""
    parts: list[str] = []
    for job, files in sub_jobs:
        ended: str = "still open" if job.open else job.status
        holder: str = f", assigned to {job.assignee.removeprefix('team:')}" if job.assignee else ""
        text: str = last_text(job, files) or "(nothing was written)"
        parts.append(f"## #{job.number} {job.title}: {ended}{holder}\n\n{text}")
    return JobFile(RESULTS_FILE, step, "\n\n".join(parts), at)
