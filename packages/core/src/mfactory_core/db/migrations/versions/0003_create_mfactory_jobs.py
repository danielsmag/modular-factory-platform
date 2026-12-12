"""Create the jobs and job files tables.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# pipe_declaration is json, not jsonb: jsonb reorders keys, and the order of a pipe's steps and outcomes is
# what the page shows. run_after, claimed_by and claimed_until are the worker's: it claims a running job whose
# run_after has come and whose claim has run out, with FOR UPDATE SKIP LOCKED.
_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS mfactory_jobs (
        id               bigserial PRIMARY KEY,
        project          text NOT NULL,
        pipe             text NOT NULL,
        pipe_digest      text NOT NULL,
        pipe_declaration json NOT NULL,
        title            text NOT NULL,
        text             text NOT NULL,
        status           text NOT NULL,
        step             text NOT NULL,
        step_type        text NOT NULL,
        taken            jsonb NOT NULL DEFAULT '{}',
        history          jsonb NOT NULL DEFAULT '[]',
        attempts         integer NOT NULL DEFAULT 0,
        note             text NOT NULL DEFAULT '',
        version          integer NOT NULL DEFAULT 1,
        created_at       timestamptz NOT NULL DEFAULT now(),
        updated_at       timestamptz NOT NULL DEFAULT now(),
        finished_at      timestamptz,
        run_after        timestamptz NOT NULL DEFAULT now(),
        claimed_by       text,
        claimed_until    timestamptz
    )
    """,
    "CREATE INDEX IF NOT EXISTS mfactory_jobs_project ON mfactory_jobs (project, id DESC)",
    """
    CREATE INDEX IF NOT EXISTS mfactory_jobs_to_claim ON mfactory_jobs (step_type, run_after)
    WHERE status = 'running'
    """,
    """
    CREATE TABLE IF NOT EXISTS mfactory_job_files (
        id      bigserial PRIMARY KEY,
        job_id  bigint NOT NULL REFERENCES mfactory_jobs (id) ON DELETE CASCADE,
        name    text NOT NULL,
        step    text NOT NULL,
        body    text NOT NULL,
        at      timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS mfactory_job_files_job ON mfactory_job_files (job_id, at)",
)


def upgrade() -> None:
    for statement in _STATEMENTS:
        op.execute(sa.text(statement))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS mfactory_job_files"))
    op.execute(sa.text("DROP TABLE IF EXISTS mfactory_jobs"))
