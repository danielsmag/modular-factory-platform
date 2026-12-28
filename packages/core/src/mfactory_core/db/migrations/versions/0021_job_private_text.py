"""Jobs whose agents read other systems, and whose repository is public.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text("ALTER TABLE mfactory_jobs ADD COLUMN IF NOT EXISTS private_text boolean NOT NULL DEFAULT false")
    )


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE mfactory_jobs DROP COLUMN IF EXISTS private_text"))
