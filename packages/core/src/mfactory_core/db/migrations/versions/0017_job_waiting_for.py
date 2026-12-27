"""Who or what a job waits for.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            ALTER TABLE mfactory_jobs
                ADD COLUMN IF NOT EXISTS waiting_for text NOT NULL DEFAULT '',
                ADD COLUMN IF NOT EXISTS waiting_reason text NOT NULL DEFAULT '',
                ADD COLUMN IF NOT EXISTS waiting_by text NOT NULL DEFAULT '',
                ADD COLUMN IF NOT EXISTS waiting_since timestamptz
            """
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            """
            ALTER TABLE mfactory_jobs
                DROP COLUMN IF EXISTS waiting_for,
                DROP COLUMN IF EXISTS waiting_reason,
                DROP COLUMN IF EXISTS waiting_by,
                DROP COLUMN IF EXISTS waiting_since
            """
        )
    )
