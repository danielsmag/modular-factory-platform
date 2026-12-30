"""Questions people ask a job's agent about a run, and what it answered.

A question is a row a worker takes, so an answer survives a caller that went away. It is no part of the job: no step
reads it, and the job's version, claim and cost do not change. A question is tried once, because asking again costs
again: one whose worker stopped is failed, and the person decides.
"""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Final, Literal, Protocol

import psycopg
from psycopg.errors import UniqueViolation

from mfactory_core.db import DatabaseSchema
from mfactory_core.errors import DatabaseError
from mfactory_core.init import DATABASE_ENV
from mfactory_core.jobs.model import JobError
from mfactory_core.usage import TokenUsage

QUESTIONS_TABLE: Final = "mfactory_job_questions"
MAX_QUESTION_CHARS: Final = 4_000
MAX_QUESTIONS: Final = 50
"""The most questions one job takes."""
GIVEN_UP_MINUTES: Final = 10
"""A question a worker took longer ago than this, and did not end, is failed."""
GIVEN_UP: Final = "the worker stopped before it answered"

type QuestionStatus = Literal["waiting", "working", "answered", "failed"]
"""``waiting``: no worker took it yet. The last two are end states."""


class QuestionError(JobError):
    """The question cannot be asked, kept or read."""


@dataclass(frozen=True, slots=True)
class Question:
    id: int
    job_id: int
    run_id: int
    """The run it is about. The same for a whole conversation."""
    conversation: int
    """The id of the conversation's first question."""
    asked_by: str
    """The username of who asked, "" with sign-in off."""
    question: str
    asked_at: datetime
    status: QuestionStatus = "waiting"
    worker: str | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    answer: str = ""
    error: str = ""
    model: str = ""
    usage: TokenUsage | None = None
    cost: Decimal | None = None
    """The estimated cost in dollars of ``usage``. None: no price is known. Never part of the job's cost."""

    @property
    def open(self) -> bool:
        return self.status in ("waiting", "working")


class QuestionStore(Protocol):
    """Keeps questions and their answers."""

    def ask(self, job_id: int, run_id: int, asked_by: str, question: str, conversation: int | None = None) -> Question:
        """Keep a question as ``waiting``. Without ``conversation`` it begins one. Raises QuestionError when the
        conversation has an open question."""
        ...

    def get(self, question_id: int) -> Question | None: ...

    def conversation(self, conversation: int) -> list[Question]:
        """Its questions, oldest first."""
        ...

    def count(self, job_id: int) -> int:
        """How many questions the job was ever asked."""
        ...

    def claim(self, worker: str) -> Question | None:
        """Take the oldest waiting question, as ``working``."""
        ...

    def finish(
        self,
        question_id: int,
        worker: str,
        *,
        answer: str = "",
        error: str = "",
        model: str = "",
        usage: TokenUsage | None = None,
        cost: Decimal | None = None,
    ) -> bool:
        """End a question the worker holds: ``failed`` with an ``error``, else ``answered``. False, and nothing is
        kept, when it is no longer the worker's."""
        ...


_COLUMNS: Final = (
    "id, job_id, run_id, conversation, asked_by, question, asked_at, status, worker, started_at, ended_at, answer, "
    "error, model, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost_usd"
)


def _question(row: Sequence[Any]) -> Question:
    *head, read, written, cached, stored, cost = row
    usage: TokenUsage | None = None if read is None else TokenUsage(read, written or 0, cached or 0, stored or 0)
    return Question(*head, usage=usage, cost=cost)


class PostgresQuestionStore:
    """In the platform's database, like the jobs: a connection is opened per call, and the table comes from Alembic."""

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
            raise QuestionError(
                f"cannot reach the database ({DATABASE_ENV}): {str(e).strip().splitlines()[0]}"
            ) from None
        except DatabaseError as e:
            raise QuestionError(str(e).splitlines()[0]) from None

    @staticmethod
    def _give_up(db: psycopg.Connection[Any]) -> None:
        """Fail what a stopped worker left. Done on reads too, for when no worker is left to do it."""
        db.execute(
            f"""UPDATE {QUESTIONS_TABLE} SET status = 'failed', error = %s, ended_at = now()
            WHERE status = 'working' AND started_at < now() - make_interval(mins => %s)""",
            (GIVEN_UP, GIVEN_UP_MINUTES),
        )

    def ask(self, job_id: int, run_id: int, asked_by: str, question: str, conversation: int | None = None) -> Question:
        try:
            with self._db() as db:
                row = db.execute(
                    f"""WITH new AS (SELECT nextval(pg_get_serial_sequence('{QUESTIONS_TABLE}', 'id')) AS id)
                    INSERT INTO {QUESTIONS_TABLE} (id, conversation, job_id, run_id, asked_by, question)
                    SELECT id, COALESCE(%s::bigint, id), %s, %s, %s, %s FROM new RETURNING {_COLUMNS}""",
                    (conversation, job_id, run_id, asked_by, question),
                ).fetchone()
        except UniqueViolation:
            raise QuestionError(f"conversation {conversation} already has a question without an answer") from None
        assert row is not None  # INSERT ... RETURNING gives a row
        return _question(row)

    def get(self, question_id: int) -> Question | None:
        with self._db() as db:
            self._give_up(db)
            row = db.execute(f"SELECT {_COLUMNS} FROM {QUESTIONS_TABLE} WHERE id = %s", (question_id,)).fetchone()
        return None if row is None else _question(row)

    def conversation(self, conversation: int) -> list[Question]:
        with self._db() as db:
            self._give_up(db)
            rows = db.execute(
                f"SELECT {_COLUMNS} FROM {QUESTIONS_TABLE} WHERE conversation = %s ORDER BY id", (conversation,)
            ).fetchall()
        return [_question(row) for row in rows]

    def count(self, job_id: int) -> int:
        with self._db() as db:
            row = db.execute(f"SELECT count(*) FROM {QUESTIONS_TABLE} WHERE job_id = %s", (job_id,)).fetchone()
        assert row is not None  # an aggregate query gives a row
        return int(row[0])

    def claim(self, worker: str) -> Question | None:
        with self._db() as db:
            self._give_up(db)
            row = db.execute(
                f"""UPDATE {QUESTIONS_TABLE} SET status = 'working', worker = %s, started_at = now()
                WHERE id = (SELECT id FROM {QUESTIONS_TABLE} WHERE status = 'waiting'
                    ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
                RETURNING {_COLUMNS}""",
                (worker,),
            ).fetchone()
        return None if row is None else _question(row)

    def finish(
        self,
        question_id: int,
        worker: str,
        *,
        answer: str = "",
        error: str = "",
        model: str = "",
        usage: TokenUsage | None = None,
        cost: Decimal | None = None,
    ) -> bool:
        used: tuple[int | None, ...] = (None, None, None, None)
        if usage is not None:
            used = (usage.input_tokens, usage.output_tokens, usage.cache_read_tokens, usage.cache_write_tokens)
        with self._db() as db:
            row = db.execute(
                f"""UPDATE {QUESTIONS_TABLE} SET status = %s, ended_at = now(), answer = %s, error = %s, model = %s,
                input_tokens = %s, output_tokens = %s, cache_read_tokens = %s, cache_write_tokens = %s, cost_usd = %s
                WHERE id = %s AND worker = %s AND status = 'working' RETURNING id""",
                ("failed" if error else "answered", answer, error, model, *used, cost, question_id, worker),
            ).fetchone()
        return row is not None
