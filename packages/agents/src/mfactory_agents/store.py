"""Where deployments and eval runs are kept: PostgreSQL, in the platform's own database.

``AgentStore`` is what the API and ``Deployer`` use, so a test can pass an in-memory one.
``PostgresAgentStore`` is the real one, in the style of the connections' PostgreSQL store: the address is
``MFACTORY_DATABASE_URL``, a connection is opened per call, and the tables come from Alembic
(``mfactory-init`` applies it; the first use here applies it too).
"""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Protocol

import psycopg
from psycopg.types.json import Jsonb

from mfactory_agents.evals import CaseResult, EvalReport, passes
from mfactory_agents.model import AgentError
from mfactory_agents.records import results_from_json, results_to_json
from mfactory_core.db import DatabaseSchema
from mfactory_core.errors import DatabaseError
from mfactory_core.init import DATABASE_ENV

RUNS_TABLE: Final = "mfactory_eval_runs"
DEPLOYMENTS_TABLE: Final = "mfactory_agent_deployments"
_RUN_COLUMNS: Final = (
    "id, agent, content_hash, model, passed, total, pass_rate, required_rate, source, started_at, seconds"
)
_DEPLOYMENT_COLUMNS: Final = "id, name, version, content_hash, spec, files, eval_run_id, deployed_at"
_RUN_LIMIT: Final = 500


class AgentStoreError(AgentError):
    """The database cannot be reached or the schema cannot be applied."""


@dataclass(frozen=True, slots=True)
class Deployment:
    """One numbered snapshot of an agent. The running system uses an agent's latest."""

    id: int
    name: str
    version: int
    """Counted per agent, from 1."""
    content_hash: str
    spec: Mapping[str, Any]
    """The agent's settings and merged prompt as deployed: see ``spec_json``."""
    files: Mapping[str, str]
    """Every file of the agent's folder, by path, as deployed. A job reads ``tools.py`` from here."""
    eval_run_id: int | None
    deployed_at: datetime


@dataclass(frozen=True, slots=True)
class EvalRunSummary:
    """One stored eval run without its cases: what a table of runs shows."""

    id: int
    agent: str
    content_hash: str
    model: str
    passed: int
    total: int
    pass_rate: float
    required_rate: float
    source: str
    """Where the run came from: ``cli``."""
    started_at: datetime
    seconds: float

    @property
    def ok(self) -> bool:
        return passes(self.passed, self.total, self.required_rate)


@dataclass(frozen=True, slots=True)
class EvalRun:
    summary: EvalRunSummary
    results: tuple[CaseResult, ...]


class AgentStore(Protocol):
    """Keeps eval runs and deployments."""

    def save_run(self, report: EvalReport, source: str) -> EvalRunSummary: ...

    def runs(self, agent: str | None = None, limit: int = 100) -> list[EvalRunSummary]:
        """Newest first, of one agent or of all."""
        ...

    def latest_runs(self) -> dict[str, EvalRunSummary]:
        """The newest run of each agent that has one."""
        ...

    def run(self, run_id: int) -> EvalRun | None: ...

    def deploy(
        self,
        name: str,
        content_hash: str,
        spec: Mapping[str, Any],
        files: Mapping[str, str],
        eval_run_id: int | None,
    ) -> Deployment:
        """Store a new snapshot as the agent's next version."""
        ...

    def deployments(self, name: str) -> list[Deployment]:
        """One agent's versions, newest first."""
        ...

    def latest_deployments(self) -> dict[str, Deployment]:
        """The newest version of each deployed agent."""
        ...


@dataclass(frozen=True, slots=True)
class AgentStoreState:
    """The store, or why there is none. A database that is not set up never stops the API."""

    store: AgentStore | None
    error: str | None = None


def agent_store_state(env: Mapping[str, str]) -> AgentStoreState:
    url: str | None = env.get(DATABASE_ENV)
    if not url:
        return AgentStoreState(None, f"deployments and eval runs need the platform database: set {DATABASE_ENV}")
    return AgentStoreState(PostgresAgentStore(url))


def _summary(row: tuple[Any, ...]) -> EvalRunSummary:
    return EvalRunSummary(*row)


def _deployment(row: tuple[Any, ...]) -> Deployment:
    return Deployment(*row)


class PostgresAgentStore:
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
            raise AgentStoreError(
                f"cannot reach the database ({DATABASE_ENV}): {str(e).strip().splitlines()[0]}"
            ) from None
        except DatabaseError as e:
            raise AgentStoreError(str(e).splitlines()[0]) from None

    def save_run(self, report: EvalReport, source: str) -> EvalRunSummary:
        with self._db() as db:
            row = db.execute(
                f"""INSERT INTO {RUNS_TABLE} (agent, content_hash, model, passed, total, pass_rate, required_rate,
                cases, source, started_at, seconds) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id""",
                (
                    report.agent,
                    report.content_hash,
                    report.model,
                    report.passed,
                    report.total,
                    report.pass_rate,
                    report.required_rate,
                    Jsonb(results_to_json(report.results)),
                    source,
                    report.started_at,
                    report.seconds,
                ),
            ).fetchone()
        assert row is not None  # INSERT ... RETURNING gives a row
        return EvalRunSummary(
            row[0],
            report.agent,
            report.content_hash,
            report.model,
            report.passed,
            report.total,
            report.pass_rate,
            report.required_rate,
            source,
            report.started_at,
            report.seconds,
        )

    def runs(self, agent: str | None = None, limit: int = 100) -> list[EvalRunSummary]:
        where: str = "WHERE agent = %s" if agent is not None else ""
        arguments: tuple[Any, ...] = (agent, min(limit, _RUN_LIMIT)) if agent is not None else (min(limit, _RUN_LIMIT),)
        with self._db() as db:
            rows = db.execute(
                f"SELECT {_RUN_COLUMNS} FROM {RUNS_TABLE} {where} ORDER BY started_at DESC, id DESC LIMIT %s",
                arguments,
            ).fetchall()
        return [_summary(row) for row in rows]

    def latest_runs(self) -> dict[str, EvalRunSummary]:
        with self._db() as db:
            rows = db.execute(
                f"SELECT DISTINCT ON (agent) {_RUN_COLUMNS} FROM {RUNS_TABLE} ORDER BY agent, started_at DESC, id DESC"
            ).fetchall()
        return {row[1]: _summary(row) for row in rows}

    def run(self, run_id: int) -> EvalRun | None:
        with self._db() as db:
            row = db.execute(f"SELECT {_RUN_COLUMNS}, cases FROM {RUNS_TABLE} WHERE id = %s", (run_id,)).fetchone()
        if row is None:
            return None
        return EvalRun(_summary(row[:-1]), results_from_json(row[-1]))

    def deploy(
        self,
        name: str,
        content_hash: str,
        spec: Mapping[str, Any],
        files: Mapping[str, str],
        eval_run_id: int | None,
    ) -> Deployment:
        with self._db() as db:
            # One deploy of a name at a time, so two of them cannot both be version 4.
            db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (name,))
            version: int = db.execute(
                f"SELECT COALESCE(MAX(version), 0) + 1 FROM {DEPLOYMENTS_TABLE} WHERE name = %s", (name,)
            ).fetchone()[0]  # type: ignore[index]  # an aggregate always returns a row
            row = db.execute(
                f"""INSERT INTO {DEPLOYMENTS_TABLE} (name, version, content_hash, spec, files, eval_run_id)
                VALUES (%s, %s, %s, %s, %s, %s) RETURNING {_DEPLOYMENT_COLUMNS}""",
                (name, version, content_hash, Jsonb(dict(spec)), Jsonb(dict(files)), eval_run_id),
            ).fetchone()
        assert row is not None  # INSERT ... RETURNING gives a row
        return _deployment(row)

    def deployments(self, name: str) -> list[Deployment]:
        with self._db() as db:
            rows = db.execute(
                f"SELECT {_DEPLOYMENT_COLUMNS} FROM {DEPLOYMENTS_TABLE} WHERE name = %s ORDER BY version DESC",
                (name,),
            ).fetchall()
        return [_deployment(row) for row in rows]

    def latest_deployments(self) -> dict[str, Deployment]:
        with self._db() as db:
            rows = db.execute(
                f"SELECT DISTINCT ON (name) {_DEPLOYMENT_COLUMNS} FROM {DEPLOYMENTS_TABLE} ORDER BY name, version DESC"
            ).fetchall()
        return {row[1]: _deployment(row) for row in rows}
