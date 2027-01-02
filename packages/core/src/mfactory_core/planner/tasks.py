"""Questions the planner answers on a schedule: each hour, each day or each week.

A scheduled question is its owner's. When it is due the scheduler asks it as a message with ``source = task``, and a
worker answers it as the owner, with the rights they have then and with tools that only read: nobody is there to agree
to a change. The answer waits on their home page until they have read it.
"""

import logging
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, time, timedelta
from typing import Any, Final, Literal, Protocol
from zoneinfo import ZoneInfo

from mfactory_core.init import DATABASE_ENV
from mfactory_core.planner.messages import (
    MAX_MESSAGE_CHARS,
    MESSAGE_COLUMNS,
    MESSAGES_TABLE,
    Message,
    PlannerDatabase,
    PlannerError,
    PlannerNotFoundError,
    PlannerStoreError,
    give_up,
    message_of,
)
from mfactory_core.redact import Redactor
from mfactory_core.users import People

log = logging.getLogger("mfactory.planner")

TASKS_TABLE: Final = "mfactory_planner_tasks"
MAX_DUE: Final = 100
"""The most questions asked in one tick of the scheduler. The rest are asked in the next."""

type Every = Literal["hour", "day", "week"]
EVERY: Final[tuple[Every, ...]] = ("hour", "day", "week")
WEEKDAYS: Final = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


@dataclass(frozen=True, slots=True)
class Schedule:
    """When a question is asked, in its owner's time zone."""

    every: Every
    at: str = "09:00"
    """The time of the day, as ``HH:MM``. For ``hour`` only the minutes count."""
    weekday: int = 0
    """For ``week``: 0 is Monday."""
    tz: str = "UTC"

    def __post_init__(self) -> None:
        if self.every not in EVERY:
            raise PlannerError(f'a question is asked every {", ".join(EVERY)}, not every "{self.every}"')
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", self.at):
            raise PlannerError(f'"{self.at}" is no time of the day. Write it as 09:00')
        if not 0 <= self.weekday < len(WEEKDAYS):
            raise PlannerError("a weekday is 0, for Monday, to 6, for Sunday")
        if not known_zone(self.tz):
            raise PlannerError(f'"{self.tz}" is no time zone. Write one as Europe/Paris')

    def next_after(self, moment: datetime) -> datetime:
        """The first time after ``moment``, in UTC. Of a day on which the clock changes, the time is the local one."""
        zone = ZoneInfo(self.tz)
        at: time = time.fromisoformat(self.at)
        local: datetime = moment.astimezone(zone)
        if self.every == "hour":
            this_hour: datetime = local.replace(minute=at.minute, second=0, microsecond=0).astimezone(UTC)
            return this_hour if this_hour > moment else this_hour + timedelta(hours=1)
        for days in range(9):  # a week, and one day for a time that has passed today
            day = local.date() + timedelta(days=days)
            due: datetime = datetime.combine(day, at, zone).astimezone(UTC)
            if due > moment and (self.every == "day" or day.weekday() == self.weekday):
                return due
        raise AssertionError("a week has every weekday")

    def __str__(self) -> str:
        if self.every == "hour":
            return f"every hour at :{self.at[3:]}"
        return f"every {'day' if self.every == 'day' else WEEKDAYS[self.weekday]} at {self.at} ({self.tz})"


def known_zone(name: str) -> bool:
    try:
        ZoneInfo(name)
    except (KeyError, ValueError, OSError):  # none such, a path outside the database, and a folder of it
        return False
    return True


@dataclass(frozen=True, slots=True)
class Task:
    """A scheduled question."""

    id: int
    username: str
    """Its owner. "" with sign-in off."""
    question: str
    schedule: Schedule
    enabled: bool
    next_due: datetime
    last_asked: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SeenTask:
    """A scheduled question with its newest message, which has the answer or why there is none."""

    task: Task
    last: Message | None

    @property
    def unread(self) -> bool:
        return self.last is not None and not self.last.open and self.last.read_at is None


class TaskStore(Protocol):
    def add(self, username: str, question: str, schedule: Schedule, next_due: datetime) -> Task: ...

    def of(self, username: str) -> list[SeenTask]:
        """The user's, the oldest first."""
        ...

    def save(self, task: Task) -> bool:
        """Keep its question, schedule, ``enabled`` and ``next_due`` as they are in ``task``. False when it is gone."""
        ...

    def delete(self, username: str, task_id: int) -> bool: ...

    def read(self, username: str, task_id: int) -> bool:
        """Mark its answers as read."""
        ...

    def due(self, now: datetime) -> list[Task]:
        """Those to ask by now, the longest due first."""
        ...

    def ask(self, task: Task, now: datetime, next_due: datetime, context: str) -> bool:
        """Ask it, and move it to ``next_due``. Both or neither. False, and it only moves on, when its last message has
        no answer yet."""
        ...


_COLUMNS: Final = "id, username, question, every, at, weekday, tz, enabled, next_due, last_asked, created_at"


def _task(row: Sequence[Any]) -> Task:
    task_id, username, question, every, at, weekday, tz, *rest = row
    return Task(task_id, username, question, Schedule(every, at, weekday, tz), *rest)


class PostgresTaskStore(PlannerDatabase):
    def add(self, username: str, question: str, schedule: Schedule, next_due: datetime) -> Task:
        with self._db() as db:
            row = db.execute(
                f"""INSERT INTO {TASKS_TABLE} (username, question, every, at, weekday, tz, next_due)
                VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING {_COLUMNS}""",
                (username, question, schedule.every, schedule.at, schedule.weekday, schedule.tz, next_due),
            ).fetchone()
        assert row is not None  # INSERT ... RETURNING gives a row
        return _task(row)

    def of(self, username: str) -> list[SeenTask]:
        with self._db() as db:
            give_up(db)
            tasks = [
                _task(row)
                for row in db.execute(
                    f"SELECT {_COLUMNS} FROM {TASKS_TABLE} WHERE username = %s ORDER BY id", (username,)
                )
            ]
            rows = db.execute(
                f"""SELECT DISTINCT ON (task_id) {MESSAGE_COLUMNS} FROM {MESSAGES_TABLE} WHERE task_id = ANY(%s)
                ORDER BY task_id, id DESC""",
                ([task.id for task in tasks],),
            ).fetchall()
        last: dict[int | None, Message] = {message.task_id: message for message in map(message_of, rows)}
        return [SeenTask(task, last.get(task.id)) for task in tasks]

    def save(self, task: Task) -> bool:
        at: Schedule = task.schedule
        return self._one(
            f"""UPDATE {TASKS_TABLE} SET question = %s, every = %s, at = %s, weekday = %s, tz = %s, enabled = %s,
            next_due = %s WHERE id = %s RETURNING id""",
            (task.question, at.every, at.at, at.weekday, at.tz, task.enabled, task.next_due, task.id),
        )

    def delete(self, username: str, task_id: int) -> bool:
        return self._one(f"DELETE FROM {TASKS_TABLE} WHERE id = %s AND username = %s RETURNING id", (task_id, username))

    def read(self, username: str, task_id: int) -> bool:
        with self._db() as db:
            db.execute(
                f"""UPDATE {MESSAGES_TABLE} SET read_at = now() WHERE task_id = %s AND username = %s
                AND read_at IS NULL AND status IN ('answered', 'failed')""",
                (task_id, username),
            )
            row = db.execute(f"SELECT id FROM {TASKS_TABLE} WHERE id = %s AND username = %s", (task_id, username))
            return row.fetchone() is not None

    def due(self, now: datetime) -> list[Task]:
        with self._db() as db:
            rows = db.execute(
                f"SELECT {_COLUMNS} FROM {TASKS_TABLE} WHERE enabled AND next_due <= %s ORDER BY next_due, id LIMIT %s",
                (now, MAX_DUE),
            ).fetchall()
        return [_task(row) for row in rows]

    def ask(self, task: Task, now: datetime, next_due: datetime, context: str) -> bool:
        with self._db() as db:  # one transaction
            give_up(db)
            moved = db.execute(
                f"""UPDATE {TASKS_TABLE} SET next_due = %s, last_asked = %s
                WHERE id = %s AND enabled AND next_due = %s RETURNING id""",
                (next_due, now, task.id, task.next_due),
            ).fetchone()
            if moved is None:  # paused, deleted or asked meanwhile
                return False
            row = db.execute(
                f"""WITH new AS (SELECT nextval(pg_get_serial_sequence('{MESSAGES_TABLE}', 'id')) AS id)
                INSERT INTO {MESSAGES_TABLE} (id, conversation, username, context, question, source, task_id, tz)
                SELECT id, id, %s, %s, %s, 'task', %s, %s FROM new WHERE NOT EXISTS (
                    SELECT 1 FROM {MESSAGES_TABLE} WHERE task_id = %s AND status IN ('waiting', 'working'))
                RETURNING id""",
                (task.username, context, task.question, task.id, task.schedule.tz, task.id),
            ).fetchone()
        return row is not None

    def _one(self, statement: str, arguments: Sequence[object]) -> bool:
        with self._db() as db:
            return db.execute(statement, arguments).fetchone() is not None


def task_store(env: Mapping[str, str]) -> TaskStore | None:
    """Where the scheduled questions are kept, or None without the platform database."""
    url: str | None = env.get(DATABASE_ENV)
    return PostgresTaskStore(url) if url else None


class Tasks:
    """What people do with their scheduled questions, and what the scheduler does with all of them."""

    def __init__(
        self,
        store: TaskStore | None,
        people: People | None,
        limit: int = 20,
        redact: Redactor | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """``store`` is None without a database, and ``people`` with sign-in off. ``limit`` is ``[planner] max_tasks``,
        how many one user may have: 0 turns them off."""
        self._store = store
        self._people = people
        self._limit = limit
        self._redact: Redactor = redact or Redactor()
        self._clock = clock

    @property
    def off(self) -> str:
        """Why nothing is asked on a schedule. "" when it is."""
        if self._store is None:
            return "it needs the platform database"
        return "" if self._limit > 0 else "[planner] max_tasks is 0 in platform.toml"

    def _ready(self) -> TaskStore:
        if self._store is None or self.off:
            raise PlannerStoreError(f"nothing is asked on a schedule: {self.off}")
        return self._store

    def add(self, username: str, question: str, schedule: Schedule) -> Task:
        store: TaskStore = self._ready()
        text: str = self._text(question)
        if len(store.of(username)) >= self._limit:
            raise PlannerError(f"you have {self._limit} scheduled questions, the most there may be. Delete one first")
        task: Task = store.add(username, text, schedule, schedule.next_after(self._clock()))
        log.info("scheduled question %s: made by %r, %s", task.id, username, schedule)
        return task

    def of(self, username: str) -> list[SeenTask]:
        return [] if self._store is None or self.off else self._store.of(username)

    def change(
        self,
        username: str,
        task_id: int,
        *,
        question: str | None = None,
        schedule: Schedule | None = None,
        on: bool | None = None,
    ) -> SeenTask:
        """Change what is given, and leave the rest. ``on`` pauses it, or lets it go on at its next time."""
        seen: SeenTask = self._own(username, task_id)
        task: Task = seen.task
        planned: Schedule = schedule or task.schedule
        changed: Task = replace(
            task,
            question=task.question if question is None else self._text(question),
            schedule=planned,
            enabled=task.enabled if on is None else on,
            next_due=planned.next_after(self._clock()),
        )
        if not self._ready().save(changed):
            raise PlannerNotFoundError(f"there is no scheduled question {task_id}")
        state: str = "on" if changed.enabled else "paused"
        log.info("scheduled question %s: changed by %r, %s, %s", task_id, username, planned, state)
        return replace(seen, task=changed)

    def delete(self, username: str, task_id: int) -> Task:
        """Delete it, and give it as it was. What it was answered stays in the database."""
        task: Task = self._own(username, task_id).task
        self._ready().delete(username, task_id)
        log.info("scheduled question %s: deleted by %r", task_id, username)
        return task

    def read(self, username: str, task_id: int) -> None:
        self._own(username, task_id)
        self._ready().read(username, task_id)

    def ask_due(self) -> list[Task]:
        """Ask what is due, and give what was asked. A time that passed while nothing ran is asked once. The questions
        of someone who is no active user any more are paused."""
        if self._store is None or self.off:
            return []
        now: datetime = self._clock()
        asked: list[Task] = []
        for task in self._store.due(now):
            if self._people is not None and (not task.username or self._people.active(task.username) is None):
                self._store.save(replace(task, enabled=False))
                log.info("scheduled question %s: paused, %r is not an active user", task.id, task.username)
                continue
            last: datetime | None = task.last_asked
            before: str = "never" if last is None else f"{last.astimezone(UTC):%Y-%m-%d %H:%M} UTC"
            context: str = f"asked {task.schedule}; the time before this: {before}"
            if self._store.ask(task, now, task.schedule.next_after(now), context):
                asked.append(task)
        return asked

    def _text(self, question: str) -> str:
        text: str = question.strip()
        if not text:
            raise PlannerError("a scheduled question needs some text")
        if len(text) > MAX_MESSAGE_CHARS:
            raise PlannerError(f"a question has at most {MAX_MESSAGE_CHARS} characters, and this one has {len(text)}")
        return self._redact(text)

    def _own(self, username: str, task_id: int) -> SeenTask:
        found: SeenTask | None = next((s for s in self._ready().of(username) if s.task.id == task_id), None)
        if found is None:
            raise PlannerNotFoundError(f"there is no scheduled question {task_id}")
        return found


def task_row(seen: SeenTask) -> dict[str, Any]:
    """A scheduled question as plain data, for the page and for a model."""
    task, last = seen.task, seen.last
    return {
        "id": task.id,
        "question": task.question,
        "when": str(task.schedule),
        "enabled": task.enabled,
        "next_due": task.next_due.isoformat() if task.enabled else None,
        "unread": seen.unread,
        "last": None
        if last is None
        else {
            "asked_at": last.asked_at.isoformat(),
            "status": last.status,
            "answer": last.answer,
            "error": last.error,
            "cost_usd": None if last.cost is None else float(last.cost),
        },
    }
