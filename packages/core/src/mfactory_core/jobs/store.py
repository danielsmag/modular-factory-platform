"""Where jobs are kept: PostgreSQL, in the platform's own database. The only record of a job.

``JobStore`` is what the API (and the worker) use, so a test can pass an in-memory one. ``PostgresJobStore``
is the real one, in the style of the agents' store: the address is ``MFACTORY_DATABASE_URL``, a connection
is opened per call, and the tables come from Alembic (``mfactory-init`` applies it; the first use here does
too).

A save names the version it read. When another save came first, it fails with JobConflictError and changes
nothing, so a person's answer and a worker's result can never both move one job. A step's files are saved
in the same transaction as the move they belong to.

A move of a job that came from an issue or a ticket also writes its outbox row, in the same transaction, when the job
is now at a human step or has ended: the comment the scheduler writes on the issue. A comment that cannot be written
stays in the outbox, with the reason on the job's ``note``.

A worker claims a running job at a step it can run with ``claim``: a lease it renews while it works. A claim is
not a move, so it does not change ``version``; the move that follows saves against the version the claim read,
and clears the claim.
"""

import secrets
from collections.abc import Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Final, Protocol

import psycopg
from psycopg.errors import UniqueViolation
from psycopg.types.json import Json, Jsonb

from mfactory_core.db import DatabaseSchema
from mfactory_core.errors import DatabaseError
from mfactory_core.init import DATABASE_ENV
from mfactory_core.jobs.activity import ActivityStore, PostgresActivityStore
from mfactory_core.jobs.comments import NOTE_PREFIX, TRACKERS, due
from mfactory_core.jobs.model import (
    OPEN_STATUSES,
    PRIORITIES,
    SUB_JOBS,
    Asked,
    Effort,
    HistoryEntry,
    IssueRef,
    IssueSource,
    Job,
    JobConflictError,
    JobError,
    JobFile,
    Outgoing,
    Priority,
    job_holder,
    job_key,
    waited_job,
)
from mfactory_core.jobs.questions import PostgresQuestionStore, QuestionStore
from mfactory_core.jobs.sub_jobs import ends_wait, results
from mfactory_core.jobs.trace import PostgresTraceStore, TraceStore
from mfactory_core.usage import TokenUsage

JOBS_TABLE: Final = "mfactory_jobs"
FILES_TABLE: Final = "mfactory_job_files"
NUMBERS_TABLE: Final = "mfactory_job_numbers"
OUTBOX_TABLE: Final = "mfactory_job_outbox"
_COLUMNS: Final = (
    "id, project, pipe, pipe_digest, pipe_declaration, title, text, status, step, step_type, created_at, "
    "taken, history, attempts, note, version, finished_at, number, issue_source, issue_key, issue_url, "
    "issue_author, issue_author_name, branch, head_sha, pr_number, pr_url, issue_note, assignee, "
    "waiting_for, waiting_reason, waiting_by, waiting_since, parent_id, holds_parent, parent_version, "
    "priority, effort, private_text, COALESCE(claimed_until >= now(), false)"
)
_NOT_WAITING: Final = "waiting_for = '', waiting_reason = '', waiting_by = '', waiting_since = NULL"
_LIMIT: Final = 500


class JobStoreError(JobError):
    """The database cannot be reached or the schema cannot be applied."""


class JobStore(Protocol):
    """Keeps jobs and their files."""

    def create(self, job: Job) -> Job | None:
        """Store a new job and give it its ``id`` and the project's next ``number``.

        Returns None, and stores nothing, when the job comes from an issue that already has a job in the project:
        an issue gives one job, ever, and a number is not used up by the attempt.
        """
        ...

    def create_sub_job(self, job: Job, by: str, at: datetime) -> Job:
        """Store a new job, as ``create`` does, and make its parent (``parent_id``) wait for it, in one transaction.

        Raises JobConflictError, and stores nothing, for a parent that has finished meanwhile, is itself a sub job, or
        waits for anything but its sub jobs.
        """
        ...

    def open_sub_jobs(
        self, job: Job, worker: str, opened: Sequence[tuple[Job, Sequence[JobFile]]], at: datetime
    ) -> None:
        """Store the sub jobs of a ``jobs`` step with the files each is given, make ``job`` wait for them, and give up
        the worker's claim on it, in one transaction.

        Raises JobConflictError, and stores nothing, when the job has moved, waits, or is no longer the worker's.
        """
        ...

    def get(self, job_id: int) -> Job | None: ...

    def named(self, job_ids: Collection[int]) -> list[Job]:
        """The jobs with those ids, in no order. One that is not there is left out."""
        ...

    def sub_jobs(self, job_id: int) -> list[Job]:
        """The job's sub jobs, oldest first."""
        ...

    def jobs(
        self,
        project: str | None = None,
        status: str | None = None,
        limit: int = 100,
        projects: Collection[str] | None = None,
        held_by: Collection[str] | None = None,
        also_held_by: Collection[str] = (),
    ) -> list[Job]:
        """Newest first, of one project or all, in one status or any.

        ``projects`` keeps only those projects' jobs, and also those ``also_held_by`` hold. ``held_by`` keeps only the
        jobs one of them holds. To hold a job is to be its assignee, or who it waits for.
        """
        ...

    def assign(self, job_id: int, holder: str) -> None:
        """Assign the job to the user or team, or with "" to nobody. Not a move: ``version`` and any claim stay."""
        ...

    def prioritize(self, job_id: int, priority: Priority) -> None:
        """Say how urgent the job is. Not a move, as ``assign`` is not."""
        ...

    def set_effort(self, job_id: int, effort: Effort) -> None:
        """Say how hard the job's agents think. Not a move, as ``assign`` is not."""
        ...

    def wait(self, job_id: int, holder: str, reason: str, by: str, at: datetime) -> None:
        """Make the job wait for the user, team or job (``job:<id>``). Not a move, as ``assign`` is not.

        Raises JobConflictError, and stores nothing, for a job waited for that has finished meanwhile.
        """
        ...

    def resume(self, job_id: int, files: Sequence[JobFile] = ()) -> None:
        """Stop the job waiting, and store the files written with that. Not a move. Its sub jobs no longer hold it."""
        ...

    def restart(self, job: Job) -> Job:
        """Store a job that starts over on another pipe. Raises JobConflictError when it has moved, or waits."""
        ...

    def save(
        self, job: Job, files: Sequence[JobFile] = (), opened: Sequence[tuple[Job, Sequence[JobFile]]] = ()
    ) -> Job:
        """Store a move and the files written with it, if nobody saved the job since ``job.version`` was read.

        Returns the job with its new version. Raises JobConflictError, and stores nothing, when someone did.
        A job from an issue that is now at a human step, or has ended, also gets its comment in the outbox. A job that
        is now ``done`` ends the wait of every job that waits for it. The last sub job to let its parent go (see
        ``sub_jobs.ends_wait``) ends the parent's, which then gets their results as a file. A job that leaves its
        ``jobs`` step waits for that step's sub jobs no longer.

        ``opened`` are sub jobs to store with the move, each with the files it is given: the job then waits for them.
        """
        ...

    def files(self, job_id: int) -> list[JobFile]:
        """Every file of the job, oldest first. A step that ran twice has two files of one name."""
        ...

    def claim(self, worker: str, step_types: Sequence[str], lease_seconds: float) -> Job | None:
        """Take the oldest running job at one of ``step_types`` that is due, not claimed and not waiting for someone,
        or None.

        The claim lasts ``lease_seconds``; ``attempts`` goes up by one. Two workers never get the same job.
        """
        ...

    def renew(self, job_id: int, worker: str, lease_seconds: float) -> bool:
        """Extend the worker's claim. False when it no longer holds the job: it ran out, or the job moved."""
        ...

    def release(self, job_id: int, worker: str, *, note: str, run_after: datetime, attempts: int) -> None:
        """Give the job back without moving it: say why in ``note``, and not before ``run_after``.

        ``attempts`` is what the job keeps. Does nothing when the worker no longer holds the claim.
        """
        ...

    def record(
        self,
        job_id: int,
        worker: str,
        *,
        branch: str | None = None,
        head_sha: str | None = None,
        pr_number: int | None = None,
        pr_url: str | None = None,
    ) -> bool:
        """Keep what a build has made so far on the job, without moving it or letting go of the claim.

        Only the values given are written. A build calls it as soon as its commit and its pull request exist, so a
        retry after a failure builds on them instead of making them again. False when the worker no longer holds the
        job: a person moved it meanwhile.
        """
        ...

    def keep_text_private(self, job_id: int) -> None:
        """What this job's agents write is not put on GitHub from now on (``Job.private_text``). Not a move."""
        ...

    def outbox(self, limit: int = 50) -> list[Outgoing]:
        """The comments not yet written on their issues, oldest first."""
        ...

    def sent(self, outgoing_id: int, comment_id: int | None = None) -> None:
        """The comment was written, as the tracker's comment ``comment_id``. Clears the job's ``note`` if it was
        only saying the comment failed."""
        ...

    def failed(self, outgoing_id: int, error: str, *, final: bool = False) -> None:
        """The comment could not be written: keep it for the next try, and say why on the job's ``note``.

        ``final`` gives it up instead, for a comment that can never be written, such as one on a deleted issue.
        """
        ...

    def asked(self, job: Job) -> Asked | None:
        """The comment that asked the job's question at its current step, once it is written on the issue, else None."""
        ...

    def ticketed(self, keys: Sequence[str]) -> set[str]:
        """Those of the Jira tickets ``keys`` that have a job, in any project."""
        ...

    def issued(self, project: str, source: IssueSource, keys: Sequence[str]) -> set[str]:
        """Those of the issues or tickets ``keys`` of ``source`` that have a job in the project."""
        ...

    def unmoved(self, project: str) -> list[Job]:
        """The project's jobs from Jira tickets that moved since ``ticket_moved`` was last told, oldest first."""
        ...

    def ticket_moved(self, job: Job, note: str = "") -> None:
        """The job's ticket has been seen to for the move ``job`` was read at. ``note`` says why it did not go along."""
        ...


@dataclass(frozen=True, slots=True)
class JobStoreState:
    """The store, or why there is none. A database that is not set up never stops the API."""

    store: JobStore | None
    error: str | None = None
    traces: TraceStore | None = None
    """What the agents did in each step. Set with the store: both live in the same database."""
    questions: QuestionStore | None = None
    """What people asked the agents about their runs. Set with the store, too."""
    activity: ActivityStore | None = None
    """The log of what people did to the jobs. Set with the store, too."""


def job_store_state(env: Mapping[str, str]) -> JobStoreState:
    url: str | None = env.get(DATABASE_ENV)
    if not url:
        return JobStoreState(None, f"jobs need the platform database: set {DATABASE_ENV}")
    return JobStoreState(
        PostgresJobStore(url),
        traces=PostgresTraceStore(url),
        questions=PostgresQuestionStore(url),
        activity=PostgresActivityStore(url),
    )


def history_to_json(history: Sequence[HistoryEntry]) -> list[dict[str, Any]]:
    return [
        {
            "step": entry.step,
            "outcome": entry.outcome,
            "to": entry.to,
            "at": entry.at.isoformat(),
            "reason": entry.reason,
            "by": entry.by,
            "by_name": entry.by_name,
            "skipped": entry.skipped,
            "usage": None
            if entry.usage is None
            else {"input_tokens": entry.usage.input_tokens, "output_tokens": entry.usage.output_tokens},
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
            by_name=row.get("by_name", ""),
            skipped=bool(row.get("skipped", False)),
            usage=TokenUsage(**row["usage"]) if row.get("usage") else None,
        )
        for row in rows
    )


def _job(row: Sequence[Any]) -> Job:
    values: list[Any] = list(row)
    values[12] = history_from_json(values[12])  # history
    number, source, key, url, author, author_name = values[17:23]
    branch, head_sha, pr_number, pr_url, note, assignee = values[23:29]
    waiting_for, waiting_reason, waiting_by, waiting_since = values[29:33]
    parent_id, holds_parent, parent_version, priority, effort, private_text, working = values[33:]
    issue: IssueRef | None = None if key is None else IssueRef(key, url, author, source, author_name)
    return Job(
        *values[:17],
        number=number,
        issue=issue,
        branch=branch,
        head_sha=head_sha,
        pr_number=pr_number,
        pr_url=pr_url,
        issue_note=note,
        assignee=assignee,
        waiting_for=waiting_for,
        waiting_reason=waiting_reason,
        waiting_by=waiting_by,
        waiting_since=waiting_since,
        parent_id=parent_id,
        holds_parent=holds_parent,
        parent_version=parent_version,
        priority=priority,
        effort=effort,
        private_text=private_text,
        working=working,
    )


def _write(db: psycopg.Connection[Any], job_id: int, files: Sequence[JobFile]) -> None:
    for file in files:
        db.execute(
            f"INSERT INTO {FILES_TABLE} (job_id, name, step, body, at) VALUES (%s, %s, %s, %s, %s)",
            (job_id, file.name, file.step, file.body, file.at),
        )


def _files(db: psycopg.Connection[Any], job_id: int) -> list[JobFile]:
    rows = db.execute(
        f"SELECT name, step, body, at FROM {FILES_TABLE} WHERE job_id = %s ORDER BY at, id", (job_id,)
    ).fetchall()
    return [JobFile(*row) for row in rows]


def _sub_jobs(db: psycopg.Connection[Any], job_id: int) -> list[Job]:
    rows = db.execute(
        f"SELECT {_COLUMNS} FROM {JOBS_TABLE} WHERE parent_id = %s ORDER BY id", (job_id,)
    ).fetchall()
    return [_job(row) for row in rows]


def _resume(db: psycopg.Connection[Any], job_id: int, files: Sequence[JobFile]) -> None:
    db.execute(f"UPDATE {JOBS_TABLE} SET {_NOT_WAITING}, run_after = now() WHERE id = %s", (job_id,))
    db.execute(f"UPDATE {JOBS_TABLE} SET holds_parent = false WHERE parent_id = %s AND holds_parent", (job_id,))
    _write(db, job_id, files)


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

    def create(self, job: Job) -> Job | None:
        issue: IssueRef | None = job.issue
        with self._db() as db:
            if issue is not None and db.execute(
                f"SELECT 1 FROM {JOBS_TABLE} WHERE project = %s AND issue_source = %s AND issue_key = %s",
                (job.project, issue.source, issue.key),
            ).fetchone():
                return None
            return self._insert(db, job)

    def create_sub_job(self, job: Job, by: str, at: datetime) -> Job:
        with self._db() as db:
            # Held until the commit: the parent cannot end, or stop waiting, between this check and the insert.
            row = db.execute(
                f"SELECT status, waiting_for, parent_id FROM {JOBS_TABLE} WHERE id = %s FOR UPDATE", (job.parent_id,)
            ).fetchone()
            if row is None or row[0] not in OPEN_STATUSES or row[1] not in ("", SUB_JOBS) or row[2] is not None:
                raise JobConflictError(f"job {job_key(job.parent_id)} takes no sub job as it is now: read it again")
            created: Job | None = self._insert(db, job)
            assert created is not None  # only a job from an issue can be refused
            if not row[1]:
                db.execute(
                    f"UPDATE {JOBS_TABLE} SET waiting_for = %s, waiting_by = %s, waiting_since = %s WHERE id = %s",
                    (SUB_JOBS, by, at, job.parent_id),
                )
        return created

    def open_sub_jobs(
        self, job: Job, worker: str, opened: Sequence[tuple[Job, Sequence[JobFile]]], at: datetime
    ) -> None:
        with self._db() as db:
            row = db.execute(
                f"""UPDATE {JOBS_TABLE} SET waiting_for = %s, waiting_since = %s, attempts = 0, note = '',
                claimed_by = NULL, claimed_until = NULL
                WHERE id = %s AND version = %s AND claimed_by = %s AND waiting_for = '' RETURNING id""",
                (SUB_JOBS, at, job.id, job.version, worker),
            ).fetchone()
            if row is None:
                raise JobConflictError(f"job {job.key} was moved by someone else since it was read: read it again")
            for new, files in opened:
                created: Job | None = self._insert(db, new)
                assert created is not None  # only a job from an issue can be refused
                _write(db, created.id, files)

    def _insert(self, db: psycopg.Connection[Any], job: Job) -> Job | None:
        """The new job with its id and number. None when another writer has stored its issue's job meanwhile."""
        issue: IssueRef | None = job.issue
        # The number and the job are one transaction, so a job that is not stored does not use up a number.
        numbered = db.execute(
            f"""INSERT INTO {NUMBERS_TABLE} (project, last) VALUES (%s, 1)
            ON CONFLICT (project) DO UPDATE SET last = {NUMBERS_TABLE}.last + 1 RETURNING last""",
            (job.project,),
        ).fetchone()
        assert numbered is not None  # INSERT ... RETURNING gives a row
        try:
            row = db.execute(
                f"""INSERT INTO {JOBS_TABLE} (project, pipe, pipe_digest, pipe_declaration, title, text, status,
                step, step_type, created_at, taken, history, attempts, note, version, finished_at, number,
                issue_source, issue_key, issue_number, issue_url, issue_author, issue_author_name,
                assignee, parent_id, holds_parent, parent_version, priority, effort, private_text)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s,
                COALESCE((SELECT private_text FROM {JOBS_TABLE} WHERE id = %s), false))
                RETURNING id""",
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
                    numbered[0],
                    issue.source if issue else None,
                    issue.key if issue else None,
                    issue.number if issue else None,
                    issue.url if issue else None,
                    issue.author if issue else None,
                    issue.author_name if issue else "",
                    job.assignee,
                    job.parent_id,
                    job.holds_parent,
                    job.parent_version,
                    job.priority,
                    job.effort,
                    job.parent_id,  # a sub job is given what its parent's agents wrote
                ),
            ).fetchone()
        except UniqueViolation:
            db.rollback()  # another writer stored this issue's job between the check and the insert
            return None
        assert row is not None  # INSERT ... RETURNING gives a row
        created: Job = replace(job, id=row[0], number=numbered[0], version=1)
        self._enqueue(db, created)
        return created

    def get(self, job_id: int) -> Job | None:
        with self._db() as db:
            row = db.execute(f"SELECT {_COLUMNS} FROM {JOBS_TABLE} WHERE id = %s", (job_id,)).fetchone()
        return None if row is None else _job(row)

    def named(self, job_ids: Collection[int]) -> list[Job]:
        if not job_ids:
            return []
        with self._db() as db:
            rows = db.execute(f"SELECT {_COLUMNS} FROM {JOBS_TABLE} WHERE id = ANY(%s)", (list(job_ids),)).fetchall()
        return [_job(row) for row in rows]

    def sub_jobs(self, job_id: int) -> list[Job]:
        with self._db() as db:
            return _sub_jobs(db, job_id)

    def jobs(
        self,
        project: str | None = None,
        status: str | None = None,
        limit: int = 100,
        projects: Collection[str] | None = None,
        held_by: Collection[str] | None = None,
        also_held_by: Collection[str] = (),
    ) -> list[Job]:
        where: list[str] = []
        arguments: list[Any] = []
        if project is not None:
            where.append("project = %s")
            arguments.append(project)
        if status is not None:
            where.append("status = %s")
            arguments.append(status)
        if projects is not None:
            where.append("(project = ANY(%s) OR assignee = ANY(%s) OR waiting_for = ANY(%s))")
            arguments += [list(projects), list(also_held_by), list(also_held_by)]
        if held_by is not None:
            where.append("(assignee = ANY(%s) OR waiting_for = ANY(%s))")
            arguments += [list(held_by), list(held_by)]
        clause: str = f"WHERE {' AND '.join(where)}" if where else ""
        with self._db() as db:
            rows = db.execute(
                f"SELECT {_COLUMNS} FROM {JOBS_TABLE} {clause} ORDER BY id DESC LIMIT %s",
                (*arguments, min(limit, _LIMIT)),
            ).fetchall()
        return [_job(row) for row in rows]

    def assign(self, job_id: int, holder: str) -> None:
        with self._db() as db:
            db.execute(f"UPDATE {JOBS_TABLE} SET assignee = %s WHERE id = %s", (holder, job_id))

    def prioritize(self, job_id: int, priority: Priority) -> None:
        with self._db() as db:
            db.execute(f"UPDATE {JOBS_TABLE} SET priority = %s WHERE id = %s", (priority, job_id))

    def set_effort(self, job_id: int, effort: Effort) -> None:
        with self._db() as db:
            db.execute(f"UPDATE {JOBS_TABLE} SET effort = %s WHERE id = %s", (effort, job_id))

    def wait(self, job_id: int, holder: str, reason: str, by: str, at: datetime) -> None:
        with self._db() as db:
            target: int | None = waited_job(holder)
            if target is not None:
                # Held until the commit, so the job cannot end between this check and the wait being stored.
                row = db.execute(f"SELECT status FROM {JOBS_TABLE} WHERE id = %s FOR SHARE", (target,)).fetchone()
                if row is None or row[0] not in OPEN_STATUSES:
                    why: str = "has finished meanwhile: there is nothing to wait for"
                    raise JobConflictError(f"job {job_key(target)} {why}")
            db.execute(
                f"""UPDATE {JOBS_TABLE} SET waiting_for = %s, waiting_reason = %s, waiting_by = %s,
                waiting_since = %s WHERE id = %s""",
                (holder, reason, by, at, job_id),
            )

    def resume(self, job_id: int, files: Sequence[JobFile] = ()) -> None:
        with self._db() as db:
            # The job first and its sub jobs after it, the order ``save`` takes them in.
            _resume(db, job_id, files)

    def restart(self, job: Job) -> Job:
        with self._db() as db:
            row = db.execute(
                f"""UPDATE {JOBS_TABLE} SET pipe = %s, pipe_digest = %s, pipe_declaration = %s, status = %s, step = %s,
                step_type = %s, taken = %s, history = %s, attempts = 0, note = '', version = version + 1,
                updated_at = now(), run_after = now() WHERE id = %s AND version = %s AND waiting_for = ''
                RETURNING version""",
                (
                    job.pipe,
                    job.pipe_digest,
                    Json(dict(job.pipe_declaration)),
                    job.status,
                    job.step,
                    job.step_type,
                    Jsonb(dict(job.taken)),
                    Jsonb(history_to_json(job.history)),
                    job.id,
                    job.version,
                ),
            ).fetchone()
        if row is None:
            raise JobConflictError(f"job {job.key} was moved by someone else since it was read: read it again")
        return replace(job, version=row[0])

    def save(
        self, job: Job, files: Sequence[JobFile] = (), opened: Sequence[tuple[Job, Sequence[JobFile]]] = ()
    ) -> Job:
        with self._db() as db:
            parent = None
            if job.parent_id is not None:
                # Held until the commit, so of two sub jobs that end together the second sees that the first has.
                parent = db.execute(
                    f"SELECT waiting_for, step FROM {JOBS_TABLE} WHERE id = %s FOR UPDATE", (job.parent_id,)
                ).fetchone()
            # A move also releases the job: the worker that held it is done, or a person moved it past the worker.
            row = db.execute(
                f"""UPDATE {JOBS_TABLE} SET status = %s, step = %s, step_type = %s, taken = %s, history = %s,
                attempts = %s, note = %s, finished_at = %s, branch = %s, head_sha = %s, pr_number = %s, pr_url = %s,
                version = version + 1, updated_at = now(), run_after = now(), claimed_by = NULL, claimed_until = NULL
                {"" if job.open else ", " + _NOT_WAITING}
                WHERE id = %s AND version = %s RETURNING version, private_text""",
                (
                    job.status,
                    job.step,
                    job.step_type,
                    Jsonb(dict(job.taken)),
                    Jsonb(history_to_json(job.history)),
                    job.attempts,
                    job.note,
                    job.finished_at,
                    job.branch,
                    job.head_sha,
                    job.pr_number,
                    job.pr_url,
                    job.id,
                    job.version,
                ),
            ).fetchone()
            if row is None:
                raise JobConflictError(f"job {job.key} was moved by someone else since it was read: read it again")
            _write(db, job.id, files)
            # Only a `jobs` step's own sub jobs: a wait a person asked for outlasts a move.
            left = db.execute(
                f"""UPDATE {JOBS_TABLE} SET holds_parent = false
                WHERE parent_id = %s AND holds_parent AND parent_version IS NOT NULL RETURNING id""",
                (job.id,),
            ).fetchone()
            if left is not None:
                db.execute(f"UPDATE {JOBS_TABLE} SET {_NOT_WAITING} WHERE id = %s", (job.id,))
            if opened:  # in this transaction, so no worker takes the job's next step before it waits
                at: datetime = datetime.now(UTC)
                # In one order, so two jobs that open in the same projects cannot each hold a number the other needs.
                for new, given in sorted(opened, key=lambda pair: pair[0].project):
                    created: Job | None = self._insert(db, new)
                    assert created is not None  # only a job from an issue can be refused
                    _write(db, created.id, given)
                db.execute(
                    f"UPDATE {JOBS_TABLE} SET waiting_for = %s, waiting_since = %s WHERE id = %s",
                    (SUB_JOBS, at, job.id),
                )
            if job.status == "done":  # who waited for this job goes on, at once
                db.execute(
                    f"UPDATE {JOBS_TABLE} SET {_NOT_WAITING}, run_after = now() WHERE waiting_for = %s",
                    (job_holder(job.id),),
                )
            if not job.open and job.parent_id is not None and parent is not None and parent[0] == SUB_JOBS:
                siblings: list[Job] = _sub_jobs(db, job.parent_id)
                if ends_wait(siblings):
                    written = [(other, _files(db, other.id)) for other in siblings]
                    _resume(db, job.parent_id, [results(parent[1], written, datetime.now(UTC))])
            moved: Job = replace(job, version=row[0], private_text=row[1], working=False)  # a move releases the claim
            if not moved.open or left is not None:  # a job that ended waits for nobody
                moved = replace(moved, waiting_for="", waiting_reason="", waiting_by="", waiting_since=None)
            if opened:
                moved = replace(moved, waiting_for=SUB_JOBS, waiting_since=at)
            self._enqueue(db, moved)
        return moved

    def _enqueue(self, db: psycopg.Connection[Any], job: Job) -> None:
        """Write the comment this version of the job owes its issue, in the transaction that stored the version."""
        if job.issue is None or (job.open and job.status != "waiting"):
            return  # most moves: nothing is owed, and the files are not read
        owed: tuple[str, str] | None = due(job, _files(db, job.id))
        if owed is not None:
            db.execute(
                f"""INSERT INTO {OUTBOX_TABLE} (job_id, version, kind, body, token) VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (job_id, version) DO NOTHING""",
                (job.id, job.version, owed[0], owed[1], secrets.token_hex(8)),
            )

    def files(self, job_id: int) -> list[JobFile]:
        with self._db() as db:
            return _files(db, job_id)

    def claim(self, worker: str, step_types: Sequence[str], lease_seconds: float) -> Job | None:
        with self._db() as db:
            row = db.execute(
                f"""UPDATE {JOBS_TABLE} SET claimed_by = %s, claimed_until = now() + make_interval(secs => %s),
                attempts = attempts + 1
                WHERE id = (SELECT id FROM {JOBS_TABLE}
                    WHERE status = 'running' AND step_type = ANY(%s) AND run_after <= now() AND waiting_for = ''
                    AND (claimed_until IS NULL OR claimed_until < now())
                    ORDER BY array_position(%s::text[], priority), run_after, id FOR UPDATE SKIP LOCKED LIMIT 1)
                RETURNING {_COLUMNS}""",
                (worker, lease_seconds, list(step_types), list(PRIORITIES)),
            ).fetchone()
        return None if row is None else _job(row)

    def renew(self, job_id: int, worker: str, lease_seconds: float) -> bool:
        with self._db() as db:
            row = db.execute(
                f"""UPDATE {JOBS_TABLE} SET claimed_until = now() + make_interval(secs => %s)
                WHERE id = %s AND claimed_by = %s AND claimed_until >= now() RETURNING id""",
                (lease_seconds, job_id, worker),
            ).fetchone()
        return row is not None

    def release(self, job_id: int, worker: str, *, note: str, run_after: datetime, attempts: int) -> None:
        with self._db() as db:
            db.execute(
                f"""UPDATE {JOBS_TABLE} SET note = %s, run_after = %s, attempts = %s, claimed_by = NULL,
                claimed_until = NULL WHERE id = %s AND claimed_by = %s""",
                (note, run_after, attempts, job_id, worker),
            )

    def record(
        self,
        job_id: int,
        worker: str,
        *,
        branch: str | None = None,
        head_sha: str | None = None,
        pr_number: int | None = None,
        pr_url: str | None = None,
    ) -> bool:
        with self._db() as db:
            row = db.execute(
                f"""UPDATE {JOBS_TABLE} SET branch = COALESCE(%s, branch), head_sha = COALESCE(%s, head_sha),
                pr_number = COALESCE(%s, pr_number), pr_url = COALESCE(%s, pr_url)
                WHERE id = %s AND claimed_by = %s AND claimed_until >= now() RETURNING id""",
                (branch, head_sha, pr_number, pr_url, job_id, worker),
            ).fetchone()
        return row is not None

    def keep_text_private(self, job_id: int) -> None:
        with self._db() as db:
            db.execute(f"UPDATE {JOBS_TABLE} SET private_text = true WHERE id = %s", (job_id,))

    def outbox(self, limit: int = 50) -> list[Outgoing]:
        with self._db() as db:
            rows = db.execute(
                f"""SELECT o.id, o.job_id, o.version, o.kind, o.body, o.token, j.project, j.issue_source,
                j.issue_key, o.created_at FROM {OUTBOX_TABLE} o JOIN {JOBS_TABLE} j ON j.id = o.job_id
                WHERE o.sent_at IS NULL ORDER BY o.id LIMIT %s""",
                (limit,),
            ).fetchall()
        return [Outgoing(*row) for row in rows]

    def sent(self, outgoing_id: int, comment_id: int | None = None) -> None:
        with self._db() as db:
            row = db.execute(
                f"""UPDATE {OUTBOX_TABLE} SET sent_at = now(), error = '', comment_id = %s WHERE id = %s
                RETURNING job_id, version""",
                (comment_id, outgoing_id),
            ).fetchone()
            if row is not None:  # the job is no longer saying the comment failed
                db.execute(
                    f"UPDATE {JOBS_TABLE} SET note = '' WHERE id = %s AND version = %s AND note LIKE %s",
                    (row[0], row[1], NOTE_PREFIX + "%"),
                )

    def failed(self, outgoing_id: int, error: str, *, final: bool = False) -> None:
        with self._db() as db:
            row = db.execute(
                f"""UPDATE {OUTBOX_TABLE} SET error = %s, sent_at = CASE WHEN %s THEN now() END WHERE id = %s
                RETURNING job_id, version, (SELECT issue_source FROM {JOBS_TABLE} WHERE id = job_id)""",
                (error, final, outgoing_id),
            ).fetchone()
            if row is not None and not final:  # only while the job is still at the move the comment is about
                db.execute(
                    f"UPDATE {JOBS_TABLE} SET note = %s WHERE id = %s AND version = %s",
                    (f"{NOTE_PREFIX}{TRACKERS[row[2]]}: {error}", row[0], row[1]),
                )

    def asked(self, job: Job) -> Asked | None:
        with self._db() as db:
            row = db.execute(
                f"""SELECT comment_id, created_at FROM {OUTBOX_TABLE}
                WHERE job_id = %s AND version = %s AND kind = 'ask' AND sent_at IS NOT NULL""",
                (job.id, job.version),
            ).fetchone()
        return None if row is None else Asked(*row)

    def ticketed(self, keys: Sequence[str]) -> set[str]:
        with self._db() as db:
            rows = db.execute(
                f"SELECT DISTINCT issue_key FROM {JOBS_TABLE} WHERE issue_source = 'jira' AND issue_key = ANY(%s)",
                (list(keys),),
            ).fetchall()
        return {row[0] for row in rows}

    def issued(self, project: str, source: IssueSource, keys: Sequence[str]) -> set[str]:
        with self._db() as db:
            rows = db.execute(
                f"""SELECT issue_key FROM {JOBS_TABLE}
                WHERE project = %s AND issue_source = %s AND issue_key = ANY(%s)""",
                (project, source, list(keys)),
            ).fetchall()
        return {row[0] for row in rows}

    def unmoved(self, project: str) -> list[Job]:
        with self._db() as db:
            rows = db.execute(
                f"""SELECT {_COLUMNS} FROM {JOBS_TABLE}
                WHERE project = %s AND issue_source = 'jira' AND issue_moved <> version ORDER BY id LIMIT %s""",
                (project, _LIMIT),
            ).fetchall()
        return [_job(row) for row in rows]

    def ticket_moved(self, job: Job, note: str = "") -> None:
        with self._db() as db:
            db.execute(
                f"UPDATE {JOBS_TABLE} SET issue_moved = %s, issue_note = %s WHERE id = %s", (job.version, note, job.id)
            )
