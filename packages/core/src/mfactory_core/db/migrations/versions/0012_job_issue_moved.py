"""Remember which move of a job its Jira ticket has followed.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# issue_moved is the job's version the ticket was last seen to for; issue_note is why it did not go along then. The jobs
# there are count as seen to, so the first run moves no ticket for a step its job entered long ago.
_UP: tuple[str, ...] = (
    """
    ALTER TABLE mfactory_jobs
        ADD COLUMN IF NOT EXISTS issue_moved  integer NOT NULL DEFAULT 0,
        ADD COLUMN IF NOT EXISTS issue_note   text NOT NULL DEFAULT ''
    """,
    "UPDATE mfactory_jobs SET issue_moved = version",
)
_DOWN: tuple[str, ...] = (
    "ALTER TABLE mfactory_jobs DROP COLUMN IF EXISTS issue_note, DROP COLUMN IF EXISTS issue_moved",
)


def upgrade() -> None:
    for statement in _UP:
        op.execute(sa.text(statement))


def downgrade() -> None:
    for statement in _DOWN:
        op.execute(sa.text(statement))
