"""Stand-ins the tests share. ``tests/`` is on the import path, so a test does ``from fakes import MemoryJobStore``."""

from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from mfactory_core.jobs import Job, JobConflictError, JobFile


class MemoryJobStore:
    """JobStore in memory, with the same version check and claim rules as PostgreSQL's."""

    def __init__(self, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.rows: dict[int, Job] = {}
        self.written: dict[int, list[JobFile]] = {}
        self.due: dict[int, datetime] = {}
        self.claims: dict[int, tuple[str, datetime]] = {}
        self._clock = clock

    def create(self, job: Job) -> Job | None:
        if job.issue is not None and any(
            j.project == job.project and j.issue and j.issue.number == job.issue.number for j in self.rows.values()
        ):
            return None  # as the unique index on (project, issue_number)
        number: int = 1 + sum(1 for j in self.rows.values() if j.project == job.project)
        job = replace(job, id=len(self.rows) + 1, number=number, version=1)
        self.rows[job.id] = job
        self.due[job.id] = self._clock()
        return job

    def get(self, job_id: int) -> Job | None:
        return self.rows.get(job_id)

    def jobs(self, project: str | None = None, status: str | None = None, limit: int = 100) -> list[Job]:
        return [j for j in reversed(self.rows.values()) if project in (None, j.project) and status in (None, j.status)]

    def save(self, job: Job, files: Sequence[JobFile] = ()) -> Job:
        if self.rows[job.id].version != job.version:
            raise JobConflictError(f"job {job.id} was moved by someone else since it was read: read it again")
        self.rows[job.id] = replace(job, version=job.version + 1)
        self.written.setdefault(job.id, []).extend(files)
        self.due[job.id] = self._clock()
        self.claims.pop(job.id, None)
        return self.rows[job.id]

    def files(self, job_id: int) -> list[JobFile]:
        return list(self.written.get(job_id, []))

    def claim(self, worker: str, step_types: Sequence[str], lease_seconds: float) -> Job | None:
        now: datetime = self._clock()
        for job in sorted(self.rows.values(), key=lambda j: (self.due[j.id], j.id)):  # as PostgreSQL's ORDER BY
            held: tuple[str, datetime] | None = self.claims.get(job.id)
            if (
                job.status == "running"
                and job.step_type in step_types
                and self.due[job.id] <= now
                and (held is None or held[1] < now)
            ):
                self.claims[job.id] = (worker, now + timedelta(seconds=lease_seconds))
                self.rows[job.id] = job = replace(job, attempts=job.attempts + 1)
                return job
        return None

    def renew(self, job_id: int, worker: str, lease_seconds: float) -> bool:
        held: tuple[str, datetime] | None = self.claims.get(job_id)
        if held is None or held[0] != worker:
            return False
        self.claims[job_id] = (worker, self._clock() + timedelta(seconds=lease_seconds))
        return True

    def release(self, job_id: int, worker: str, *, note: str, run_after: datetime, attempts: int) -> None:
        held: tuple[str, datetime] | None = self.claims.get(job_id)
        if held is None or held[0] != worker:
            return
        self.rows[job_id] = replace(self.rows[job_id], note=note, attempts=attempts)
        self.due[job_id] = run_after
        del self.claims[job_id]
