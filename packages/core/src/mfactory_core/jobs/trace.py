"""What an agent did in a step, kept so a page can show it while it happens and after.

A ``Run`` is one try of a step by a worker. Its ``TraceEvent``s are the items of the work, in order: ``text`` is a
stretch of the model's answer (it grows while the model writes, then is ``done``), ``tool`` is one tool call (it is
``running`` until its answer arrives), ``note`` is something the platform did (a commit, a pull request) and ``error``
is why the run failed. An event keeps its ``seq`` for good, and is changed in place, so a page draws one card per call.

Every write moves the event's ``rev`` to a new, larger number. A reader keeps the largest ``rev`` it has seen and asks
for what is after it. ``PostgresTraceStore`` also sends a ``NOTIFY`` on each write, so the API can wake a page's stream
instead of polling.
"""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Final, Literal, Protocol

import psycopg
from psycopg.types.json import Jsonb

from mfactory_core.db import DatabaseSchema
from mfactory_core.errors import DatabaseError
from mfactory_core.init import DATABASE_ENV
from mfactory_core.jobs.model import JobError
from mfactory_core.usage import TokenUsage

RUNS_TABLE: Final = "mfactory_job_runs"
EVENTS_TABLE: Final = "mfactory_job_events"
CHANNEL: Final = "mfactory_trace"
"""The channel each write notifies. The payload is ``<job id>:<run id>:<rev>``."""

MAX_TOOL_OUTPUT_CHARS: Final = 20_000
"""The most of one tool's answer that a trace keeps. The workspace tools already cut theirs to this."""
MAX_TEXT_CHARS: Final = 200_000
"""The most of one model turn's text that a trace keeps."""
MAX_EVENTS: Final = 5_000
"""The most events one run keeps. The run says so in a last note and stops writing."""

PRUNE_BATCH: Final = 500
"""How many runs one statement of ``prune`` takes the events of."""

REMOTE_MODEL: Final = "a2a:"
"""What a run's ``model`` starts with when a remote agent did it: its name and version follow."""

ABANDONED: Final = "The worker stopped before this run ended."

type RunStatus = Literal["running", "succeeded", "failed", "dropped"]
"""``dropped``: the step finished, but a person had moved the job first, so the worker's result was thrown away."""
type EventKind = Literal["text", "tool", "note", "error"]


class TraceError(JobError):
    """The trace cannot be read or written."""


class RunClosedError(TraceError):
    """A write to a run that is no longer ``running``: it ended, or a newer try of the job ended it as abandoned."""


@dataclass(frozen=True, slots=True)
class Run:
    id: int
    job_id: int
    step: str
    visit: int
    """The job's ``version`` when the run began: the same step visited twice has two visits."""
    attempt: int
    """How many times a worker had tried this visit of the step, this one included."""
    agent: str
    model: str
    worker: str
    status: RunStatus
    started_at: datetime
    ended_at: datetime | None = None
    outcome: str | None = None
    error: str = ""
    usage: TokenUsage | None = None
    """The tokens so far while the run goes on, and the run's total when it has ended."""
    cost: Decimal | None = None
    """The estimated cost in dollars of ``usage``, as it was worked out when it was written. None: no price is known."""
    events_removed_at: datetime | None = None
    """When retention removed the run's events. The run, its tokens and its cost stay."""
    remote_task: str | None = None
    """The id of the task a remote agent does for this run. None: the platform runs the agent, or none was given yet."""
    remote_connection: str | None = None
    """The connection that task was given over, and is asked about."""


@dataclass(frozen=True, slots=True)
class TraceEvent:
    run_id: int
    seq: int
    rev: int
    at: datetime
    kind: EventKind
    data: Mapping[str, Any]


class TraceStore(Protocol):
    """Keeps runs and their events."""

    def start_run(
        self, job_id: int, *, step: str, visit: int, attempt: int, agent: str, model: str, worker: str
    ) -> Run:
        """Open a run, as ``running``. One of the job's earlier runs still ``running`` is ended as failed, but for one
        with a remote task: that may still be going on, and is for ``remote_runs``."""
        ...

    def set_remote_task(self, run_id: int, connection: str, task_id: str) -> None:
        """Keep the task a remote agent does for the run. Raises ``RunClosedError`` when it is not ``running``."""
        ...

    def remote_runs(self) -> list[Run]:
        """Every run, of any job, that is ``running`` and has a remote task, oldest first."""
        ...

    def append(self, run_id: int, kind: EventKind, data: Mapping[str, Any]) -> TraceEvent:
        """Add an event after the run's last one. Raises ``RunClosedError`` when the run is not ``running``."""
        ...

    def update(self, run_id: int, seq: int, data: Mapping[str, Any]) -> TraceEvent:
        """Replace an event's data, and move its ``rev``. Raises ``RunClosedError`` when the run is not ``running``."""
        ...

    def finish_run(
        self,
        run_id: int,
        status: RunStatus,
        *,
        outcome: str | None = None,
        error: str = "",
        usage: TokenUsage | None = None,
        cost: Decimal | None = None,
    ) -> None:
        """End a run that is ``running``. Raises ``RunClosedError`` for one that already ended."""
        ...

    def set_usage(self, run_id: int, usage: TokenUsage, cost: Decimal | None) -> None:
        """Replace the tokens and the cost of a run that goes on, so a page can show them live.

        Raises ``RunClosedError`` when the run is not ``running``."""
        ...

    def run(self, run_id: int) -> Run | None: ...

    def runs(self, job_id: int) -> list[Run]:
        """The job's runs, oldest first."""
        ...

    def prune(self, before: datetime) -> int:
        """Delete the events of the runs that ended before ``before``, and mark those runs. Returns how many."""
        ...

    def events(self, run_id: int, after_rev: int = 0, limit: int = 1000) -> list[TraceEvent]:
        """The run's events that changed after ``after_rev``, in the order of their ``rev``."""
        ...


def clip(text: str, limit: int) -> str:
    """``text`` cut to ``limit`` characters, saying how much was left out."""
    return text if len(text) <= limit else f"{text[:limit]}\n… ({len(text) - limit} more characters not kept)"


_RUN_COLUMNS: Final = (
    "id, job_id, step, visit, attempt, agent, model, worker, status, started_at, ended_at, outcome, error, "
    "input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost_usd, events_removed_at, "
    "remote_task, remote_connection"
)
_EVENT_COLUMNS: Final = "run_id, seq, rev, at, kind, data"


def _run(row: Sequence[Any]) -> Run:
    *head, input_tokens, output_tokens, cache_read, cache_write, cost, removed, task, connection = row
    usage: TokenUsage | None = None
    if input_tokens is not None:
        usage = TokenUsage(input_tokens, output_tokens or 0, cache_read or 0, cache_write or 0)
    return Run(
        *head[:9],
        started_at=head[9],
        ended_at=head[10],
        outcome=head[11],
        error=head[12],
        usage=usage,
        cost=cost,
        events_removed_at=removed,
        remote_task=task,
        remote_connection=connection,
    )


def _usage_values(usage: TokenUsage | None) -> tuple[int | None, ...]:
    if usage is None:
        return (None, None, None, None)
    return (usage.input_tokens, usage.output_tokens, usage.cache_read_tokens, usage.cache_write_tokens)


def _event(row: Sequence[Any]) -> TraceEvent:
    return TraceEvent(*row)


class PostgresTraceStore:
    """In the platform's database, like the jobs: a connection is opened per call, and the tables come from Alembic."""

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
            raise TraceError(
                f"cannot reach the database ({DATABASE_ENV}): {str(e).strip().splitlines()[0]}"
            ) from None
        except DatabaseError as e:
            raise TraceError(str(e).splitlines()[0]) from None

    @staticmethod
    def _notify(db: psycopg.Connection[Any], job_id: int, run_id: int, rev: int) -> None:
        db.execute("SELECT pg_notify(%s, %s)", (CHANNEL, f"{job_id}:{run_id}:{rev}"))

    def start_run(
        self, job_id: int, *, step: str, visit: int, attempt: int, agent: str, model: str, worker: str
    ) -> Run:
        with self._db() as db:
            # One worker holds a job at a time, so a run of this job that still says it is running is one whose worker
            # died: say so, or the page shows it running for good.
            db.execute(
                f"""UPDATE {RUNS_TABLE} SET status = 'failed', error = %s, ended_at = now()
                WHERE job_id = %s AND status = 'running' AND remote_task IS NULL""",
                (ABANDONED, job_id),
            )
            row = db.execute(
                f"""INSERT INTO {RUNS_TABLE} (job_id, step, visit, attempt, agent, model, worker)
                VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING {_RUN_COLUMNS}""",
                (job_id, step, visit, attempt, agent, model, worker),
            ).fetchone()
            assert row is not None  # INSERT ... RETURNING gives a row
            self._notify(db, job_id, row[0], 0)
        return _run(row)

    def set_remote_task(self, run_id: int, connection: str, task_id: str) -> None:
        with self._db() as db:
            row = db.execute(
                f"""UPDATE {RUNS_TABLE} SET remote_connection = %s, remote_task = %s
                WHERE id = %s AND status = 'running' RETURNING job_id""",
                (connection, task_id, run_id),
            ).fetchone()
            if row is None:
                raise RunClosedError(f"run {run_id} is not running")
            self._notify(db, row[0], run_id, 0)

    def remote_runs(self) -> list[Run]:
        with self._db() as db:
            rows = db.execute(
                f"""SELECT {_RUN_COLUMNS} FROM {RUNS_TABLE}
                WHERE status = 'running' AND remote_task IS NOT NULL ORDER BY id"""
            ).fetchall()
        return [_run(row) for row in rows]

    def append(self, run_id: int, kind: EventKind, data: Mapping[str, Any]) -> TraceEvent:
        with self._db() as db:
            row = db.execute(
                f"""INSERT INTO {EVENTS_TABLE} (run_id, seq, kind, data)
                SELECT %s, (SELECT COALESCE(MAX(seq) + 1, 0) FROM {EVENTS_TABLE} WHERE run_id = %s), %s, %s
                WHERE EXISTS (SELECT 1 FROM {RUNS_TABLE} WHERE id = %s AND status = 'running')
                RETURNING {_EVENT_COLUMNS}""",
                (run_id, run_id, kind, Jsonb(dict(data)), run_id),
            ).fetchone()
            if row is None:
                raise RunClosedError(f"run {run_id} is not running")
            self._notify_run(db, run_id, row[2])
        return _event(row)

    def update(self, run_id: int, seq: int, data: Mapping[str, Any]) -> TraceEvent:
        with self._db() as db:
            row = db.execute(
                f"""UPDATE {EVENTS_TABLE} SET data = %s, rev = nextval('mfactory_job_events_rev')
                WHERE run_id = %s AND seq = %s
                AND EXISTS (SELECT 1 FROM {RUNS_TABLE} WHERE id = %s AND status = 'running')
                RETURNING {_EVENT_COLUMNS}""",
                (Jsonb(dict(data)), run_id, seq, run_id),
            ).fetchone()
            if row is None:
                found = db.execute(f"SELECT status FROM {RUNS_TABLE} WHERE id = %s", (run_id,)).fetchone()
                if found is not None and found[0] != "running":
                    raise RunClosedError(f"run {run_id} is not running")
                raise TraceError(f"run {run_id} has no event {seq}")
            self._notify_run(db, run_id, row[2])
        return _event(row)

    def _notify_run(self, db: psycopg.Connection[Any], run_id: int, rev: int) -> None:
        job = db.execute(f"SELECT job_id FROM {RUNS_TABLE} WHERE id = %s", (run_id,)).fetchone()
        if job is not None:
            self._notify(db, job[0], run_id, rev)

    def finish_run(
        self,
        run_id: int,
        status: RunStatus,
        *,
        outcome: str | None = None,
        error: str = "",
        usage: TokenUsage | None = None,
        cost: Decimal | None = None,
    ) -> None:
        with self._db() as db:
            row = db.execute(
                f"""UPDATE {RUNS_TABLE} SET status = %s, outcome = %s, error = %s, ended_at = now(),
                input_tokens = %s, output_tokens = %s, cache_read_tokens = %s, cache_write_tokens = %s, cost_usd = %s
                WHERE id = %s AND status = 'running' RETURNING job_id""",
                (status, outcome, error, *_usage_values(usage), cost, run_id),
            ).fetchone()
            if row is None:
                raise RunClosedError(f"run {run_id} is not running")
            self._notify(db, row[0], run_id, 0)

    def set_usage(self, run_id: int, usage: TokenUsage, cost: Decimal | None) -> None:
        with self._db() as db:
            row = db.execute(
                f"""UPDATE {RUNS_TABLE} SET input_tokens = %s, output_tokens = %s, cache_read_tokens = %s,
                cache_write_tokens = %s, cost_usd = %s WHERE id = %s AND status = 'running' RETURNING job_id""",
                (*_usage_values(usage), cost, run_id),
            ).fetchone()
            if row is None:
                raise RunClosedError(f"run {run_id} is not running")
            self._notify(db, row[0], run_id, 0)

    def run(self, run_id: int) -> Run | None:
        with self._db() as db:
            row = db.execute(f"SELECT {_RUN_COLUMNS} FROM {RUNS_TABLE} WHERE id = %s", (run_id,)).fetchone()
        return None if row is None else _run(row)

    def runs(self, job_id: int) -> list[Run]:
        with self._db() as db:
            rows = db.execute(
                f"SELECT {_RUN_COLUMNS} FROM {RUNS_TABLE} WHERE job_id = %s ORDER BY id", (job_id,)
            ).fetchall()
        return [_run(row) for row in rows]

    def prune(self, before: datetime) -> int:
        deleted: int = 0
        while True:  # a batch of runs at a time, so one pass never holds a lock on much of the table
            with self._db() as db:
                row = db.execute(
                    f"""WITH old AS (
                        SELECT id FROM {RUNS_TABLE}
                        WHERE ended_at < %s AND events_removed_at IS NULL
                        ORDER BY ended_at LIMIT %s FOR UPDATE SKIP LOCKED),
                    gone AS (DELETE FROM {EVENTS_TABLE} WHERE run_id IN (SELECT id FROM old) RETURNING 1),
                    marked AS (UPDATE {RUNS_TABLE} SET events_removed_at = now()
                        WHERE id IN (SELECT id FROM old) RETURNING 1)
                    SELECT (SELECT count(*) FROM marked), (SELECT count(*) FROM gone)""",
                    (before, PRUNE_BATCH),
                ).fetchone()
            assert row is not None  # an aggregate query gives a row
            runs, events = row
            deleted += events
            if runs < PRUNE_BATCH:
                return deleted

    def events(self, run_id: int, after_rev: int = 0, limit: int = 1000) -> list[TraceEvent]:
        with self._db() as db:
            rows = db.execute(
                f"""SELECT {_EVENT_COLUMNS} FROM {EVENTS_TABLE} WHERE run_id = %s AND rev > %s
                ORDER BY rev LIMIT %s""",
                (run_id, after_rev, limit),
            ).fetchall()
        return [_event(row) for row in rows]
