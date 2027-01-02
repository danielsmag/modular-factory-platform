"""What people ask the planner, and what it answered. A scan of the open jobs is a message too, from nobody, and so is
each time a scheduled question is asked (``tasks.py``).

A message is a row a worker takes, as a question to a job's agent is (``jobs/questions.py``): the API runs no agents,
and an answer survives a page that was closed. It is tried once, because asking again costs again: one whose worker
stopped is failed, and the person decides.
"""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Final, Literal, Protocol

import psycopg
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from mfactory_core.db import DatabaseSchema
from mfactory_core.errors import DatabaseError, FactoryError
from mfactory_core.init import DATABASE_ENV
from mfactory_core.usage import TokenUsage

MESSAGES_TABLE: Final = "mfactory_planner_messages"
MAX_MESSAGE_CHARS: Final = 4_000
MAX_LISTED: Final = 50
"""The most conversations a person is shown."""
GIVEN_UP_MINUTES: Final = 15
"""A message a worker took longer ago than this, and did not end, is failed. Longer than the agent's own timeout."""
GIVEN_UP: Final = "the worker stopped before it answered"

type MessageSource = Literal["chat", "mcp", "scan", "task"]
"""Where a message is from: a person in the page's chat or through a coding tool (``mcp``), or the scheduler, which asks
for a scan of the open jobs and asks a person's scheduled question (``task``)."""

type MessageStatus = Literal["waiting", "working", "answered", "failed"]
"""``waiting``: no worker took it yet. The last two are end states."""


class PlannerError(FactoryError):
    """The planner cannot be asked so."""


class PlannerNotFoundError(PlannerError):
    """There is no such message or conversation of this person's."""


class PlannerStoreError(PlannerError):
    """The database cannot be reached or the schema cannot be applied."""


@dataclass(frozen=True, slots=True)
class PlannerCall:
    """One thing the planner looked at or changed, as the page shows it. What the tool answered is not kept."""

    tool: str
    args: dict[str, Any]
    status: Literal["running", "ok", "error"] = "running"
    change: bool = False
    """It changes something, and does not only look."""


@dataclass(frozen=True, slots=True)
class Message:
    id: int
    conversation: int
    """The id of the conversation's first message."""
    username: str
    """Who asked, "" with sign-in off. The planner sees what they see."""
    context: str
    """The page they were on, such as ``job MF-55``, "" for none. Of a scheduled question, when it is asked."""
    question: str
    asked_at: datetime
    status: MessageStatus = "waiting"
    worker: str | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    answer: str = ""
    error: str = ""
    calls: tuple[PlannerCall, ...] = ()
    model: str = ""
    usage: TokenUsage | None = None
    cost: Decimal | None = None
    """The estimated cost in dollars of ``usage``. None: no price is known."""
    source: MessageSource = "chat"
    """It decides what the planner may do for it, so nothing a person sends sets it."""
    task_id: int | None = None
    """The scheduled question it asks, when ``source`` is ``task``."""
    tz: str = ""
    """The time zone of who asked. "" when it is not known."""
    read_at: datetime | None = None
    """When its owner read the answer. Kept only for a scheduled question."""

    @property
    def open(self) -> bool:
        return self.status in ("waiting", "working")


@dataclass(frozen=True, slots=True)
class Conversation:
    """A conversation in a list of them."""

    id: int
    title: str
    """Its first question."""
    at: datetime
    """When something was last asked in it."""


class PlannerStore(Protocol):
    def ask(
        self,
        username: str,
        question: str,
        context: str = "",
        conversation: int | None = None,
        tz: str = "",
        source: MessageSource = "chat",
    ) -> Message:
        """Keep a message as ``waiting``. Without ``conversation`` it begins one. Raises PlannerError when the
        conversation has a message without an answer."""
        ...

    def message(self, message_id: int) -> Message | None: ...

    def conversation(self, conversation: int) -> list[Message]:
        """Its messages, oldest first."""
        ...

    def conversations(self, username: str) -> list[Conversation]:
        """The user's from the page's chat, the last asked first."""
        ...

    def add_scan(self) -> Message:
        """Ask for a scan of the open jobs: a message with no author and no question."""
        ...

    def last_scan(self, *, answered: bool = False) -> Message | None:
        """The newest scan, or the newest that was ``answered``."""
        ...

    def claim(self, worker: str, source: MessageSource) -> Message | None:
        """Take the oldest waiting message of that source, as ``working``."""
        ...

    def progress(self, message_id: int, worker: str, calls: Sequence[PlannerCall]) -> None:
        """Keep what the planner has done so far."""
        ...

    def finish(
        self,
        message_id: int,
        worker: str,
        *,
        answer: str = "",
        error: str = "",
        model: str = "",
        usage: TokenUsage | None = None,
        cost: Decimal | None = None,
    ) -> bool:
        """End a message the worker holds: ``failed`` with an ``error``, else ``answered``. False, and nothing is
        kept, when it is no longer the worker's."""
        ...


MESSAGE_COLUMNS: Final = (
    "id, conversation, username, context, question, asked_at, status, worker, started_at, ended_at, answer, error, "
    "calls, model, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost_usd, source, "
    "task_id, tz, read_at"
)


def message_of(row: Sequence[Any]) -> Message:
    *head, calls, model, read, written, cached, stored, cost, source, task_id, tz, read_at = row
    usage: TokenUsage | None = None if read is None else TokenUsage(read, written or 0, cached or 0, stored or 0)
    made = tuple(PlannerCall(**call) for call in calls)
    return Message(
        *head,
        calls=made,
        model=model,
        usage=usage,
        cost=cost,
        source=source,
        task_id=task_id,
        tz=tz,
        read_at=read_at,
    )


def give_up(db: psycopg.Connection[Any]) -> None:
    """Fail what a stopped worker left. Done on reads too, for when no worker is left to do it."""
    db.execute(
        f"""UPDATE {MESSAGES_TABLE} SET status = 'failed', error = %s, ended_at = now()
        WHERE status = 'working' AND started_at < now() - make_interval(mins => %s)""",
        (GIVEN_UP, GIVEN_UP_MINUTES),
    )


class PlannerDatabase:
    """The platform's database, as the planner's stores use it: a connection is opened per call, and the tables come
    from Alembic."""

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
            raise PlannerStoreError(
                f"cannot reach the database ({DATABASE_ENV}): {str(e).strip().splitlines()[0]}"
            ) from None
        except DatabaseError as e:
            raise PlannerStoreError(str(e).splitlines()[0]) from None


class PostgresPlannerStore(PlannerDatabase):
    def ask(
        self,
        username: str,
        question: str,
        context: str = "",
        conversation: int | None = None,
        tz: str = "",
        source: MessageSource = "chat",
    ) -> Message:
        try:
            with self._db() as db:
                row = db.execute(
                    f"""WITH new AS (SELECT nextval(pg_get_serial_sequence('{MESSAGES_TABLE}', 'id')) AS id)
                    INSERT INTO {MESSAGES_TABLE} (id, conversation, username, context, question, tz, source)
                    SELECT id, COALESCE(%s::bigint, id), %s, %s, %s, %s, %s FROM new RETURNING {MESSAGE_COLUMNS}""",
                    (conversation, username, context, question, tz, source),
                ).fetchone()
        except UniqueViolation:
            raise PlannerError("the planner has not answered your last message yet") from None
        assert row is not None  # INSERT ... RETURNING gives a row
        return message_of(row)

    def message(self, message_id: int) -> Message | None:
        with self._db() as db:
            give_up(db)
            row = db.execute(
                f"SELECT {MESSAGE_COLUMNS} FROM {MESSAGES_TABLE} WHERE id = %s", (message_id,)
            ).fetchone()
        return None if row is None else message_of(row)

    def conversation(self, conversation: int) -> list[Message]:
        with self._db() as db:
            give_up(db)
            rows = db.execute(
                f"SELECT {MESSAGE_COLUMNS} FROM {MESSAGES_TABLE} WHERE conversation = %s ORDER BY id", (conversation,)
            ).fetchall()
        return [message_of(row) for row in rows]

    def conversations(self, username: str) -> list[Conversation]:
        with self._db() as db:
            rows = db.execute(
                f"""SELECT first.id, first.question, found.at FROM
                (SELECT conversation, max(asked_at) AS at FROM {MESSAGES_TABLE} WHERE username = %s
                    AND source = 'chat' GROUP BY conversation ORDER BY at DESC LIMIT %s) AS found
                JOIN {MESSAGES_TABLE} AS first ON first.id = found.conversation ORDER BY found.at DESC""",
                (username, MAX_LISTED),
            ).fetchall()
        return [Conversation(*row) for row in rows]

    def add_scan(self) -> Message:
        with self._db() as db:
            row = db.execute(
                f"""WITH new AS (SELECT nextval(pg_get_serial_sequence('{MESSAGES_TABLE}', 'id')) AS id)
                INSERT INTO {MESSAGES_TABLE} (id, conversation, question, source)
                SELECT id, id, '', 'scan' FROM new RETURNING {MESSAGE_COLUMNS}"""
            ).fetchone()
        assert row is not None  # INSERT ... RETURNING gives a row
        return message_of(row)

    def last_scan(self, *, answered: bool = False) -> Message | None:
        only: str = "AND status = 'answered'" if answered else ""
        with self._db() as db:
            give_up(db)
            row = db.execute(
                f"SELECT {MESSAGE_COLUMNS} FROM {MESSAGES_TABLE} WHERE source = 'scan' {only} ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return None if row is None else message_of(row)

    def claim(self, worker: str, source: MessageSource) -> Message | None:
        with self._db() as db:
            give_up(db)
            row = db.execute(
                f"""UPDATE {MESSAGES_TABLE} SET status = 'working', worker = %s, started_at = now()
                WHERE id = (SELECT id FROM {MESSAGES_TABLE} WHERE status = 'waiting' AND source = %s
                    ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
                RETURNING {MESSAGE_COLUMNS}""",
                (worker, source),
            ).fetchone()
        return None if row is None else message_of(row)

    def progress(self, message_id: int, worker: str, calls: Sequence[PlannerCall]) -> None:
        with self._db() as db:
            db.execute(
                f"UPDATE {MESSAGES_TABLE} SET calls = %s WHERE id = %s AND worker = %s AND status = 'working'",
                (Jsonb([asdict(call) for call in calls]), message_id, worker),
            )

    def finish(
        self,
        message_id: int,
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
                f"""UPDATE {MESSAGES_TABLE} SET status = %s, ended_at = now(), answer = %s, error = %s, model = %s,
                input_tokens = %s, output_tokens = %s, cache_read_tokens = %s, cache_write_tokens = %s, cost_usd = %s
                WHERE id = %s AND worker = %s AND status = 'working' RETURNING id""",
                ("failed" if error else "answered", answer, error, model, *used, cost, message_id, worker),
            ).fetchone()
        return row is not None


def planner_store(env: Mapping[str, str]) -> PlannerStore | None:
    """Where the messages are kept, or None without the platform database."""
    url: str | None = env.get(DATABASE_ENV)
    return PostgresPlannerStore(url) if url else None
