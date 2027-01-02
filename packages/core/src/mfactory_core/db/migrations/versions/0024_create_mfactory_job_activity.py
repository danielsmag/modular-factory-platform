"""The log of what people did to a job.

Revision ID: 0024
Revises: 0023
Create Date: 2027-01-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# `username` is no reference to a user: the log outlives the user it names.
_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS mfactory_job_activity (
        id       bigserial PRIMARY KEY,
        job_id   bigint NOT NULL REFERENCES mfactory_jobs (id) ON DELETE CASCADE,
        at       timestamptz NOT NULL DEFAULT now(),
        username text NOT NULL DEFAULT '',
        via      text NOT NULL,
        action   text NOT NULL,
        detail   jsonb NOT NULL DEFAULT '{}'
    )
    """,
    "CREATE INDEX IF NOT EXISTS mfactory_job_activity_job ON mfactory_job_activity (job_id, id)",
)


def upgrade() -> None:
    for statement in _STATEMENTS:
        op.execute(sa.text(statement))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS mfactory_job_activity"))
