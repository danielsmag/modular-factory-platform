"""Questions people ask a job's agent about a run, and its answers.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# `conversation` is the id of its first question. The unique index allows one open question in each, also when two are
# asked at the same moment. The other index serves the worker's look for a question, made every few seconds.
_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS mfactory_job_questions (
        id                 bigserial PRIMARY KEY,
        job_id             bigint NOT NULL REFERENCES mfactory_jobs (id) ON DELETE CASCADE,
        run_id             bigint NOT NULL REFERENCES mfactory_job_runs (id) ON DELETE CASCADE,
        conversation       bigint NOT NULL,
        asked_by           text NOT NULL DEFAULT '',
        question           text NOT NULL,
        asked_at           timestamptz NOT NULL DEFAULT now(),
        status             text NOT NULL DEFAULT 'waiting',
        worker             text,
        started_at         timestamptz,
        ended_at           timestamptz,
        answer             text NOT NULL DEFAULT '',
        error              text NOT NULL DEFAULT '',
        model              text NOT NULL DEFAULT '',
        input_tokens       integer,
        output_tokens      integer,
        cache_read_tokens  integer,
        cache_write_tokens integer,
        cost_usd           numeric(12, 6)
    )
    """,
    "CREATE INDEX IF NOT EXISTS mfactory_job_questions_job ON mfactory_job_questions (job_id, id)",
    """CREATE UNIQUE INDEX IF NOT EXISTS mfactory_job_questions_one_open ON mfactory_job_questions (conversation)
    WHERE status IN ('waiting', 'working')""",
    """CREATE INDEX IF NOT EXISTS mfactory_job_questions_open ON mfactory_job_questions (id)
    WHERE status IN ('waiting', 'working')""",
)


def upgrade() -> None:
    for statement in _STATEMENTS:
        op.execute(sa.text(statement))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS mfactory_job_questions"))
