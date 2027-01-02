"""The log of what people did to a job, whichever way in they used: who, when, through what, and what they asked for.

A job's history says how its steps ended. Assigning a job or making it wait is no move, so only this log keeps those.
``JobActions`` writes it. What the worker and the scheduler do by themselves is not here: the history and the runs are.
"""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Literal, Protocol

import psycopg
from psycopg.types.json import Jsonb

from mfactory_core.db import DatabaseSchema
from mfactory_core.errors import DatabaseError
from mfactory_core.init import DATABASE_ENV
from mfactory_core.jobs.model import JobError

ACTIVITY_TABLE: Final = "mfactory_job_activity"

type Via = Literal["page", "mcp", "planner", "finding"]
"""The way in a change came through. ``planner``: a person asked the planner in the chat, and it made the change.
``finding``: a person decided about something the planner had found."""
type Action = Literal[
    "create", "assign", "priority", "effort", "wait", "continue", "sub_job", "outcome", "pipe", "stop", "turn_down"
]
"""``turn_down``: what the planner found about the job was said not to be so. The job itself did not change."""


class ActivityError(JobError):
    """The log cannot be written or read."""


@dataclass(frozen=True, slots=True)
class Activity:
    id: int
    job_id: int
    at: datetime
    username: str
    """Who did it, "" with sign-in off."""
    via: Via
    action: Action
    detail: Mapping[str, Any] = field(default_factory=dict)
    """What was asked for, such as the new assignee, or the step and its outcome."""
    planner_message: int | None = None
    """With ``via`` planner: the id of the message that asked for it."""


class ActivityStore(Protocol):
    """Keeps the log. Nothing in it is ever changed."""

    def add(
        self,
        job_id: int,
        username: str,
        via: Via,
        action: Action,
        detail: Mapping[str, Any],
        planner_message: int | None = None,
    ) -> None: ...

    def of_job(self, job_id: int) -> list[Activity]:
        """What was done to the job, oldest first."""
        ...


class PostgresActivityStore:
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
            raise ActivityError(
                f"cannot reach the database ({DATABASE_ENV}): {str(e).strip().splitlines()[0]}"
            ) from None
        except DatabaseError as e:
            raise ActivityError(str(e).splitlines()[0]) from None

    def add(
        self,
        job_id: int,
        username: str,
        via: Via,
        action: Action,
        detail: Mapping[str, Any],
        planner_message: int | None = None,
    ) -> None:
        with self._db() as db:
            db.execute(
                f"INSERT INTO {ACTIVITY_TABLE} (job_id, username, via, action, detail, planner_message) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (job_id, username, via, action, Jsonb(dict(detail)), planner_message),
            )

    def of_job(self, job_id: int) -> list[Activity]:
        with self._db() as db:
            rows = db.execute(
                f"SELECT id, job_id, at, username, via, action, detail, planner_message FROM {ACTIVITY_TABLE} "
                "WHERE job_id = %s ORDER BY id",
                (job_id,),
            ).fetchall()
        return [Activity(*row) for row in rows]
