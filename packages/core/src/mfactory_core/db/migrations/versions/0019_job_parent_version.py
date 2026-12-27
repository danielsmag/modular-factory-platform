"""Which visit of a ``jobs`` step opened a sub job.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The parent's version while it is at the step: every move raises it, so a step visited again opens a new set, and
    # a worker that takes the same visit again finds the set it opened. NULL for a sub job a person opened.
    op.execute(sa.text("ALTER TABLE mfactory_jobs ADD COLUMN IF NOT EXISTS parent_version integer"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE mfactory_jobs DROP COLUMN IF EXISTS parent_version"))
