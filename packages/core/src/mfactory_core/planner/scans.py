"""When the planner compares the open jobs, and what it is given for it.

The scheduler adds a scan as a message from nobody, and a worker answers it. It is due ``[planner] scan_minutes`` after
the last one, and only when an open job was made or has moved since the last scan that worked: a platform where nothing
happens spends nothing.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

from mfactory_core.jobs import Job, JobService, clip
from mfactory_core.jobs.model import job_key, waited_job
from mfactory_core.planner.findings import Finding, Findings
from mfactory_core.planner.messages import Message, PlannerStore
from mfactory_core.reads import quoted

MAX_SCANNED: Final = 200
"""The most jobs one scan compares: those that changed, then the newest."""
TEXT_CHARS: Final = 500
"""How much of a job's text a scan is given. It can read the rest."""

_TASK: Final = """\
Nobody is talking to you now. You compare the open jobs, to find two things:

- `duplicate`: a job that asks for the same work as another. `job_id` is the one to give up: the later one, or the one
  that has got less far.
- `depends`: a job that cannot be done right before another one is, because it needs what that one makes or changes.
  `job_id` is the one that has to wait.

Report each with `report_finding`. People read it, and decide. Report only what you would stake your name on: the same
area, the same file or a similar title is not enough. When the texts below do not settle it, read the jobs with
`job_status` and `read_job_file`. At least one job of a pair is marked `new`: the others were compared before. Leave out
a job and its sub job, and the pairs listed as known. In `summary`, say in one sentence what makes you think so, and
write only of those two jobs. Most scans find nothing, and that is a good answer. End with one line that says what you
found."""


@dataclass(frozen=True, slots=True)
class ScanState:
    """How the scans go, for the page."""

    scanned_at: datetime | None
    """When the last scan that worked ended."""
    error: str
    """Why the last scan failed. "" when it did not."""


class Scans:
    def __init__(
        self,
        messages: PlannerStore,
        jobs: JobService,
        minutes: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """``minutes`` is ``[planner] scan_minutes``: 0 means no scans."""
        self._messages = messages
        self._jobs = jobs
        self._minutes = minutes
        self._clock = clock

    @property
    def on(self) -> bool:
        return self._minutes > 0

    def add_if_due(self) -> Message | None:
        """Ask for a scan when one is due. None when it is not."""
        if not self.on:
            return None
        last: Message | None = self._messages.last_scan()
        if last is not None and (last.open or self._clock() < last.asked_at + timedelta(minutes=self._minutes)):
            return None
        jobs: list[Job] = self._open()
        since: datetime | None = self._since()
        if len(jobs) < 2 or not any(_new(job, since) for job in jobs):
            return None
        return self._messages.add_scan()

    def text(self, findings: Findings) -> str:
        """What the agent is given: the task, and the open jobs as data."""
        since: datetime | None = self._since()
        jobs: list[Job] = sorted(self._open(), key=lambda job: (not _new(job, since), -job.id))[:MAX_SCANNED]
        given: set[int] = {job.id for job in jobs}
        rows: list[dict[str, object]] = [_row(job, new=_new(job, since)) for job in jobs]
        parts: list[str] = [_TASK, quoted("The open jobs", json.dumps(rows, ensure_ascii=False, indent=1))]
        known: list[Finding] = [f for f in findings.reported() if {f.job_id, f.other_id} <= given]
        if known:
            pairs: str = ", ".join(f"{f.kind} {job_key(f.job_id)} {job_key(f.other_id)}" for f in known)
            parts.append(f"Known already, so not to be reported again: {pairs}.")
        return "\n\n".join(parts)

    def state(self) -> ScanState:
        last, worked = self._messages.last_scan(), self._messages.last_scan(answered=True)
        return ScanState(
            None if worked is None else worked.ended_at,
            "" if last is None else last.error,
        )

    def _since(self) -> datetime | None:
        worked: Message | None = self._messages.last_scan(answered=True)
        return None if worked is None else worked.asked_at

    def _open(self) -> list[Job]:
        return [job for status in ("running", "waiting") for job in self._jobs.jobs(status=status, limit=500)]


def _new(job: Job, since: datetime | None) -> bool:
    """Whether the job was made or has moved since then."""
    moved: Sequence[datetime] = [job.created_at, *(entry.at for entry in job.history[-1:])]
    return since is None or max(moved) > since


def _row(job: Job, *, new: bool) -> dict[str, object]:
    row: dict[str, object] = {
        "job": job.key,
        "project": job.project,
        "title": job.title,
        "text": clip(job.text, TEXT_CHARS),
        "step": job.step,
    }
    if job.parent_id is not None:
        row["sub_job_of"] = job_key(job.parent_id)
    if (waited := waited_job(job.waiting_for)) is not None:
        row["waits_for"] = job_key(waited)
    return row | ({"new": True} if new else {})
