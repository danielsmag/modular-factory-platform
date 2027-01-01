"""The task a remote agent does for a run, and the connection it is asked by.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The index serves an idle worker's look for tasks left running, which is made again and again and mostly finds none.
_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE mfactory_job_runs ADD COLUMN IF NOT EXISTS remote_task text",
    "ALTER TABLE mfactory_job_runs ADD COLUMN IF NOT EXISTS remote_connection text",
    """CREATE INDEX IF NOT EXISTS mfactory_job_runs_remote ON mfactory_job_runs (id)
    WHERE status = 'running' AND remote_task IS NOT NULL""",
)


def upgrade() -> None:
    for statement in _STATEMENTS:
        op.execute(sa.text(statement))


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS mfactory_job_runs_remote"))
    op.execute(sa.text("ALTER TABLE mfactory_job_runs DROP COLUMN IF EXISTS remote_connection"))
    op.execute(sa.text("ALTER TABLE mfactory_job_runs DROP COLUMN IF EXISTS remote_task"))
