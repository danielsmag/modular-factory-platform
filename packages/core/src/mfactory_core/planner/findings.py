"""What the planner found when it compared the open jobs: two that ask for the same work, or one that needs another.

A finding is a suggestion, and changes no job. It shows to whoever sees both of its jobs, and one of them decides: hold
the job until the other is done, stop it, or turn the finding down. That goes through ``JobActions`` as that person. A
pair is found once for each kind, so one that was turned down does not come back.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Final, Literal, Protocol

from psycopg.types.json import Jsonb

from mfactory_core.init import DATABASE_ENV
from mfactory_core.jobs import Job, JobActions, JobService, Via, clip
from mfactory_core.jobs.model import waited_job
from mfactory_core.planner.messages import PlannerDatabase, PlannerError, PlannerNotFoundError, PlannerStoreError
from mfactory_core.users import Viewer

FINDINGS_TABLE: Final = "mfactory_planner_findings"
MAX_LISTED: Final = 200
"""The most findings that are read at once: those not decided yet, and then the newest."""
MAX_SUMMARY_CHARS: Final = 300
MAX_EVIDENCE: Final = 5
"""The most lines of evidence, each as long as a summary."""

type FindingKind = Literal["duplicate", "depends"]
"""``duplicate``: the job asks for the same work as the other. ``depends``: it needs what the other makes."""
type FindingStatus = Literal["open", "held", "stopped", "dismissed", "gone"]
"""``gone``: one of the jobs ended, or already waits for the other, before anybody decided."""
type Decision = Literal["hold", "stop", "dismiss"]

KINDS: Final[tuple[FindingKind, ...]] = ("duplicate", "depends")


@dataclass(frozen=True, slots=True)
class Finding:
    id: int
    kind: FindingKind
    job_id: int
    """The job that is the duplicate, or that depends: the one a decision is about."""
    other_id: int
    summary: str
    """Why, in the planner's words. It was written from the text of jobs, so it is data, as they are."""
    evidence: tuple[str, ...]
    status: FindingStatus
    decided_by: str
    """The username of who decided. "" with sign-in off, and for one that is ``gone``."""
    decided_at: datetime | None
    found_at: datetime


@dataclass(frozen=True, slots=True)
class SeenFinding:
    """A finding as one person sees it."""

    finding: Finding
    job: Job
    other: Job
    decisions: tuple[Decision, ...]
    """What they may do about it now."""


class FindingStore(Protocol):
    def add(self, kind: FindingKind, job_id: int, other_id: int, summary: str, evidence: Sequence[str]) -> bool:
        """Keep a finding as ``open``. False, and nothing is kept, when the pair was found before."""
        ...

    def get(self, finding_id: int) -> Finding | None: ...

    def listed(self) -> list[Finding]:
        """The open ones first, then the newest, at most ``MAX_LISTED``."""
        ...

    def decide(self, finding_id: int, status: FindingStatus, by: str) -> bool:
        """End an open finding. False when it is not open any more."""
        ...


_COLUMNS: Final = "id, kind, job_id, other_id, summary, evidence, status, decided_by, decided_at, found_at"


def _finding(row: Sequence[Any]) -> Finding:
    return replace(Finding(*row), evidence=tuple(row[5]))


class PostgresFindingStore(PlannerDatabase):
    def add(self, kind: FindingKind, job_id: int, other_id: int, summary: str, evidence: Sequence[str]) -> bool:
        with self._db() as db:
            row = db.execute(
                f"""INSERT INTO {FINDINGS_TABLE} (kind, job_id, other_id, summary, evidence)
                VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING id""",
                (kind, job_id, other_id, summary, Jsonb(list(evidence))),
            ).fetchone()
        return row is not None

    def get(self, finding_id: int) -> Finding | None:
        with self._db() as db:
            row = db.execute(f"SELECT {_COLUMNS} FROM {FINDINGS_TABLE} WHERE id = %s", (finding_id,)).fetchone()
        return None if row is None else _finding(row)

    def listed(self) -> list[Finding]:
        with self._db() as db:
            rows = db.execute(
                f"SELECT {_COLUMNS} FROM {FINDINGS_TABLE} ORDER BY status = 'open' DESC, id DESC LIMIT %s",
                (MAX_LISTED,),
            ).fetchall()
        return [_finding(row) for row in rows]

    def decide(self, finding_id: int, status: FindingStatus, by: str) -> bool:
        with self._db() as db:
            row = db.execute(
                f"""UPDATE {FINDINGS_TABLE} SET status = %s, decided_by = %s, decided_at = now()
                WHERE id = %s AND status = 'open' RETURNING id""",
                (status, by, finding_id),
            ).fetchone()
        return row is not None


def finding_store(env: Mapping[str, str]) -> FindingStore | None:
    """Where the findings are kept, or None without the platform database."""
    url: str | None = env.get(DATABASE_ENV)
    return PostgresFindingStore(url) if url else None


class Findings:
    def __init__(
        self, store: FindingStore | None, jobs: JobService, actions: Callable[[Viewer, Via], JobActions]
    ) -> None:
        """``store`` is None without a database. ``actions`` gives what a person may change, for the way in."""
        self._store = store
        self._jobs = jobs
        self._actions = actions

    @property
    def _kept(self) -> FindingStore:
        if self._store is None:
            raise PlannerStoreError("the planner needs the platform database")
        return self._store

    def report(self, kind: str, job_id: int, other_id: int, summary: str, evidence: Sequence[str] = ()) -> None:
        """Keep what a scan found. Raises PlannerError, or JobNotFoundError, for what is no finding."""
        found: FindingKind | None = next((each for each in KINDS if each == kind), None)
        if found is None:
            raise PlannerError(f'"{kind}" is no kind of finding. Kinds: {", ".join(KINDS)}')
        if not summary.strip():
            raise PlannerError("a finding needs a summary")
        job, other = self._jobs.get(job_id), self._jobs.get(other_id)
        if job.id == other.id:
            raise PlannerError("a finding is about two jobs")
        if job.id == other.parent_id or other.id == job.parent_id:
            raise PlannerError(f"{job.key} and {other.key} are a job and its sub job: that is known")
        if not _standing(job, other):
            raise PlannerError(f"{job.key} or {other.key} has ended, or one already waits for the other")
        lines: list[str] = [clip(line.strip(), MAX_SUMMARY_CHARS) for line in evidence if line.strip()]
        if not self._kept.add(
            found, job.id, other.id, clip(summary.strip(), MAX_SUMMARY_CHARS), lines[:MAX_EVIDENCE]
        ):
            raise PlannerError(f"{job.key} and {other.key} were reported before")

    def reported(self) -> list[Finding]:
        """Every pair kept, whatever was decided about it."""
        return self._kept.listed()

    def seen_by(self, viewer: Viewer) -> list[SeenFinding]:
        """The findings whose two jobs the viewer sees, the open ones first. One that no longer stands is ``gone``."""
        if self._store is None:
            return []
        found: list[Finding] = self._store.listed()
        jobs: dict[int, Job] = self._jobs.named({n for each in found for n in (each.job_id, each.other_id)})
        seen: list[SeenFinding] = []
        for finding in found:
            job, other = jobs.get(finding.job_id), jobs.get(finding.other_id)
            if job is None or other is None:
                continue
            if finding.status == "open" and not _standing(job, other):
                self._store.decide(finding.id, "gone", "")
                finding = replace(finding, status="gone")
            if viewer.sees_job(job) and viewer.sees_job(other):
                seen.append(SeenFinding(finding, job, other, self._decisions(viewer, finding, job)))
        return seen

    def decide(self, viewer: Viewer, finding_id: int, decision: Decision) -> None:
        """Do what the viewer decided, as them. Raises PlannerNotFoundError for a finding they do not see, PlannerError
        for one that is decided or a decision that does not fit it, and what ``JobActions`` raises."""
        finding: Finding | None = self._kept.get(finding_id)
        jobs: dict[int, Job] = {} if finding is None else self._jobs.named({finding.job_id, finding.other_id})
        if finding is None or len(jobs) < 2 or not all(viewer.sees_job(job) for job in jobs.values()):
            raise PlannerNotFoundError(f"there is no finding {finding_id}")
        job, other = jobs[finding.job_id], jobs[finding.other_id]
        if finding.status != "open" or not _standing(job, other):
            raise PlannerError("this was decided meanwhile")
        actions: JobActions = self._actions(viewer, "finding")
        status: FindingStatus
        # The job first: a decision that is refused leaves the finding open. Nothing the planner wrote goes on the job.
        if decision == "hold":
            if job.waiting_for:
                raise PlannerError(f"{job.key} already waits for something else")
            why: str = "may be a duplicate of" if finding.kind == "duplicate" else "depends on"
            actions.wait(job.id, job=other.id, reason=f"{why} {other.key}")
            status = "held"
        elif decision == "stop":
            if finding.kind != "duplicate":
                raise PlannerError(f"{job.key} is no duplicate: stop it on its page")
            actions.stop(job.id, duplicate_of=other.id)
            status = "stopped"
        else:
            actions.turn_down(job.id, finding.kind, other.id)
            status = "dismissed"
        self._kept.decide(finding_id, status, viewer.user.username if viewer.user else "")

    def _decisions(self, viewer: Viewer, finding: Finding, job: Job) -> tuple[Decision, ...]:
        if finding.status != "open":
            return ()
        may: list[Decision] = []
        if not job.waiting_for:
            may.append("hold")
        if finding.kind == "duplicate" and self._actions(viewer, "finding").may_stop(job):
            may.append("stop")
        return (*may, "dismiss")


def finding_row(seen: SeenFinding) -> dict[str, Any]:
    """A finding as plain data, for the page and for a model."""
    finding: Finding = seen.finding
    return {
        "id": finding.id,
        "kind": finding.kind,
        "job": _job_row(seen.job),
        "other": _job_row(seen.other),
        "summary": finding.summary,
        "evidence": list(finding.evidence),
        "status": finding.status,
        "decided_by": finding.decided_by,
        "found_at": finding.found_at.isoformat(),
        "decisions": list(seen.decisions),
    }


def _job_row(job: Job) -> dict[str, Any]:
    return {"id": job.id, "key": job.key, "project": job.project, "title": job.title, "status": job.status}


def _standing(job: Job, other: Job) -> bool:
    """Whether there is still something to decide: both jobs are open, and neither waits for the other."""
    waits: bool = waited_job(job.waiting_for) == other.id or waited_job(other.waiting_for) == job.id
    return job.open and other.open and not waits
