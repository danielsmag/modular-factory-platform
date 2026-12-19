"""Record each try of a step, and what happened inside it.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A run is one try of a step by a worker: it starts when the agent is given the step and ends when the step is saved,
# fails or is dropped. An event is one item of what the agent did in it: a stretch of the model's text, a tool call
# with its answer, a note of what the platform did, an error. An event is written once and may be updated while it is
# live (text grows, a tool call gets its answer), so `rev` is taken from one sequence on every write: a reader that
# has seen revision N asks for what is after N and misses nothing. Every write also does pg_notify, so the API wakes
# the page's stream without polling.
_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS mfactory_job_runs (
        id            bigserial PRIMARY KEY,
        job_id        bigint NOT NULL REFERENCES mfactory_jobs (id) ON DELETE CASCADE,
        step          text NOT NULL,
        visit         integer NOT NULL,
        attempt       integer NOT NULL,
        agent         text NOT NULL,
        model         text NOT NULL,
        worker        text NOT NULL,
        status        text NOT NULL DEFAULT 'running',
        outcome       text,
        error         text NOT NULL DEFAULT '',
        started_at    timestamptz NOT NULL DEFAULT now(),
        ended_at      timestamptz,
        input_tokens  integer,
        output_tokens integer
    )
    """,
    "CREATE INDEX IF NOT EXISTS mfactory_job_runs_job ON mfactory_job_runs (job_id, id)",
    "CREATE SEQUENCE IF NOT EXISTS mfactory_job_events_rev",
    """
    CREATE TABLE IF NOT EXISTS mfactory_job_events (
        run_id bigint NOT NULL REFERENCES mfactory_job_runs (id) ON DELETE CASCADE,
        seq    integer NOT NULL,
        rev    bigint NOT NULL DEFAULT nextval('mfactory_job_events_rev'),
        at     timestamptz NOT NULL DEFAULT now(),
        kind   text NOT NULL,
        data   jsonb NOT NULL,
        PRIMARY KEY (run_id, seq)
    )
    """,
    "CREATE INDEX IF NOT EXISTS mfactory_job_events_rev_idx ON mfactory_job_events (run_id, rev)",
)


def upgrade() -> None:
    for statement in _STATEMENTS:
        op.execute(sa.text(statement))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS mfactory_job_events"))
    op.execute(sa.text("DROP SEQUENCE IF EXISTS mfactory_job_events_rev"))
    op.execute(sa.text("DROP TABLE IF EXISTS mfactory_job_runs"))
