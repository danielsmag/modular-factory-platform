"""Say when a run's events were removed, and find the runs that are due for it.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Retention deletes a run's events after [trace] keep_days, and keeps the run row. `events_removed_at` is what tells a
# page that an empty trace is not an empty run. The partial index serves the daily look for runs that ended before the
# cut-off and have not been pruned yet.
_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE mfactory_job_runs ADD COLUMN IF NOT EXISTS events_removed_at timestamptz",
    """CREATE INDEX IF NOT EXISTS mfactory_job_runs_ended ON mfactory_job_runs (ended_at)
    WHERE events_removed_at IS NULL AND ended_at IS NOT NULL""",
)


def upgrade() -> None:
    for statement in _STATEMENTS:
        op.execute(sa.text(statement))


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS mfactory_job_runs_ended"))
    op.execute(sa.text("ALTER TABLE mfactory_job_runs DROP COLUMN IF EXISTS events_removed_at"))
