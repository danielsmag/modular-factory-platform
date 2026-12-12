"""Where jobs are kept: PostgreSQL, in the platform's own database. The only record of a job.

``JobStore`` is what the API (and the worker) use, so a test can pass an in-memory one. ``PostgresJobStore``
is the real one, in the style of the agents' store: the address is ``MFACTORY_DATABASE_URL``, a connection
is opened per call, and the tables come from Alembic (``mfactory-init`` applies it; the first use here does
too).

A save names the version it read. When another save came first, it fails with JobConflictError and changes
nothing, so a person's answer and a worker's result can never both move one job. A step's files are saved
in the same transaction as the move they belong to.
"""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Final, Protocol

import psycopg
from psycopg.types.json import Json, Jsonb

from mfactory_core.db import DatabaseSchema
from mfactory_core.errors import DatabaseError
from mfactory_core.init import DATABASE_ENV
from mfactory_core.jobs.model import HistoryEntry, Job, JobConflictError, JobError, JobFile

JOBS_TABLE: Final = "mfactory_jobs"
FILES_TABLE: Final = "mfactory_job_files"
_COLUMNS: Final = (
    "id, project, pipe, pipe_digest, pipe_declaration, title, text, status, step, step_type, created_at, "
    "taken, history, attempts, note, version, finished_at"
)
_LIMIT: Final = 500


class JobStoreError(JobError):
    """The database cannot be reached or the schema cannot be applied."""


class JobStore(Protocol):
    """Keeps jobs and their files."""

    def create(self, job: Job) -> Job:
        """Store a new job. Returns it with its ``id``."""
        ...

    def get(self, job_id: int) -> Job | None: ...

    def jobs(self, project: str | None = None, status: str | None = None, limit: int = 100) -> list[Job]:
        """Newest first, of one project or all, in one status or any."""
        ...

    def save(self, job: Job, files: Sequence[JobFile] = ()) -> Job:
        """Store a move and the files written with it, if nobody saved the job since ``job.version`` was read.

        Returns the job with its new version. Raises JobConflictError, and stores nothing, when someone did.
        """
        ...

    def files(self, job_id: int) -> list[JobFile]:
        """Every file of the job, oldest first. A step that ran twice has two files of one name."""
        ...


@dataclass(frozen=True, slots=True)
class JobStoreState:
    """The store, or why there is none. A database that is not set up never stops the API."""

    store: JobStore | None
    error: str | None = None


def job_store_state(env: Mapping[str, str]) -> JobStoreState:
    url: str | None = env.get(DATABASE_ENV)
    if not url:
        return JobStoreState(None, f"jobs need the platform database: set {DATABASE_ENV}")
    return JobStoreState(PostgresJobStore(url))


def history_to_json(history: Sequence[HistoryEntry]) -> list[dict[str, Any]]:
    return [
        {
            "step": entry.step,
            "outcome": entry.outcome,
            "to": entry.to,
            "at": entry.at.isoformat(),
            "reason": entry.reason,
            "by": entry.by,
            "skipped": entry.skipped,
        }
        for entry in history
    ]


def history_from_json(rows: Sequence[Mapping[str, Any]]) -> tuple[HistoryEntry, ...]:
    return tuple(
        HistoryEntry(
            step=row["step"],
            outcome=row.get("outcome"),
            to=row["to"],
            at=datetime.fromisoformat(row["at"]),
            reason=row.get("reason", ""),
            by=row.get("by"),
            skipped=bool(row.get("skipped", False)),
        )
        for row in rows
    )


def _job(row: Sequence[Any]) -> Job:
    values: list[Any] = list(row)
    values[12] = history_from_json(values[12])  # history
    return Job(*values)


class PostgresJobStore:
    def __init__(self, url: str) -> None:
        self._url: str = url
        self._schema: DatabaseSchema = DatabaseSchema(url)
        self._ready: bool = False

    @contextmanager
    def _db(self) -> Iterator[psycopg.Connection[Any]]:
        try:
            if not self._ready:
                self._schema.upgrade()
                self._ready = True
            with psycopg.connect(self._url, connect_timeout=5) as db:
                yield db
        except psycopg.OperationalError as e:
            raise JobStoreError(
                f"cannot reach the database ({DATABASE_ENV}): {str(e).strip().splitlines()[0]}"
            ) from None
        except DatabaseError as e:
            raise JobStoreError(str(e).splitlines()[0]) from None

    def create(self, job: Job) -> Job:
        with self._db() as db:
            row = db.execute(
                f"""INSERT INTO {JOBS_TABLE} (project, pipe, pipe_digest, pipe_declaration, title, text, status, step,
                step_type, created_at, taken, history, attempts, note, version, finished_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1, %s) RETURNING id""",
                (
                    job.project,
                    job.pipe,
                    job.pipe_digest,
                    Json(dict(job.pipe_declaration)),  # json keeps the steps' order
                    job.title,
                    job.text,
                    job.status,
                    job.step,
                    job.step_type,
                    job.created_at,
                    Jsonb(dict(job.taken)),
                    Jsonb(history_to_json(job.history)),
                    job.attempts,
                    job.note,
                    job.finished_at,
                ),
            ).fetchone()
        assert row is not None  # INSERT ... RETURNING gives a row
        return replace(job, id=row[0], version=1)

    def get(self, job_id: int) -> Job | None:
        with self._db() as db:
            row = db.execute(f"SELECT {_COLUMNS} FROM {JOBS_TABLE} WHERE id = %s", (job_id,)).fetchone()
        return None if row is None else _job(row)

    def jobs(self, project: str | None = None, status: str | None = None, limit: int = 100) -> list[Job]:
        where: list[str] = []
        arguments: list[Any] = []
        if project is not None:
            where.append("project = %s")
            arguments.append(project)
        if status is not None:
            where.append("status = %s")
            arguments.append(status)
        clause: str = f"WHERE {' AND '.join(where)}" if where else ""
        with self._db() as db:
            rows = db.execute(
                f"SELECT {_COLUMNS} FROM {JOBS_TABLE} {clause} ORDER BY id DESC LIMIT %s",
                (*arguments, min(limit, _LIMIT)),
            ).fetchall()
        return [_job(row) for row in rows]

    def save(self, job: Job, files: Sequence[JobFile] = ()) -> Job:
        with self._db() as db:
            # A move also releases the job: the worker that held it is done, or a person moved it past the worker.
            row = db.execute(
                f"""UPDATE {JOBS_TABLE} SET status = %s, step = %s, step_type = %s, taken = %s, history = %s,
                attempts = %s, note = %s, finished_at = %s, version = version + 1, updated_at = now(),
                run_after = now(), claimed_by = NULL, claimed_until = NULL
                WHERE id = %s AND version = %s RETURNING version""",
                (
                    job.status,
                    job.step,
                    job.step_type,
                    Jsonb(dict(job.taken)),
                    Jsonb(history_to_json(job.history)),
                    job.attempts,
                    job.note,
                    job.finished_at,
                    job.id,
                    job.version,
                ),
            ).fetchone()
            if row is None:
                raise JobConflictError(f"job {job.id} was moved by someone else since it was read: read it again")
            for file in files:
                db.execute(
                    f"INSERT INTO {FILES_TABLE} (job_id, name, step, body, at) VALUES (%s, %s, %s, %s, %s)",
                    (job.id, file.name, file.step, file.body, file.at),
                )
        return replace(job, version=row[0])

    def files(self, job_id: int) -> list[JobFile]:
        with self._db() as db:
            rows = db.execute(
                f"SELECT name, step, body, at FROM {FILES_TABLE} WHERE job_id = %s ORDER BY at, id", (job_id,)
            ).fetchall()
        return [JobFile(*row) for row in rows]
