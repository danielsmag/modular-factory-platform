"""Create the job outbox: the comments waiting to be written on a job's GitHub issue.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A row is written in the same transaction as the move it describes: (job_id, version) is that move, so a move has at
# most one comment. sent_at stays NULL until the scheduler has written the comment; error is why the last try failed.
# token is made up with the row and goes in the comment's hidden marker, so a crash between writing a comment and
# marking it sent never writes it twice, and nobody else can write a comment that passes for it.
_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS mfactory_job_outbox (
        id          bigserial PRIMARY KEY,
        job_id      bigint NOT NULL REFERENCES mfactory_jobs (id) ON DELETE CASCADE,
        version     integer NOT NULL,
        kind        text NOT NULL,
        body        text NOT NULL,
        token       text NOT NULL,
        created_at  timestamptz NOT NULL DEFAULT now(),
        sent_at     timestamptz,
        error       text NOT NULL DEFAULT '',
        UNIQUE (job_id, version)
    )
    """,
    "CREATE INDEX IF NOT EXISTS mfactory_job_outbox_unsent ON mfactory_job_outbox (id) WHERE sent_at IS NULL",
)


def upgrade() -> None:
    for statement in _STATEMENTS:
        op.execute(sa.text(statement))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS mfactory_job_outbox"))
