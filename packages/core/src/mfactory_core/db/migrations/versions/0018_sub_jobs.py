"""The job a job is part of.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# parent_id is the job this one was opened for. holds_parent says the parent's present wait is for this one too: it is
# cleared when that wait ends, so a sub job that was turned down does not hold a later wait.
_STATEMENTS: tuple[str, ...] = (
    """
    ALTER TABLE mfactory_jobs
        ADD COLUMN IF NOT EXISTS parent_id bigint REFERENCES mfactory_jobs (id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS holds_parent boolean NOT NULL DEFAULT false
    """,
    "CREATE INDEX IF NOT EXISTS mfactory_jobs_parent ON mfactory_jobs (parent_id) WHERE parent_id IS NOT NULL",
)


def upgrade() -> None:
    for statement in _STATEMENTS:
        op.execute(sa.text(statement))


def downgrade() -> None:
    op.execute(
        sa.text("ALTER TABLE mfactory_jobs DROP COLUMN IF EXISTS parent_id, DROP COLUMN IF EXISTS holds_parent")
    )
