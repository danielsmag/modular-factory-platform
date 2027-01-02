"""The planner's message that made a change to a job, in the log of changes.

Revision ID: 0026
Revises: 0025
Create Date: 2027-01-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE mfactory_job_activity ADD COLUMN IF NOT EXISTS planner_message bigint"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE mfactory_job_activity DROP COLUMN IF EXISTS planner_message"))
