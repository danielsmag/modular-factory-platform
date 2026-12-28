"""What a team does, for the agents that propose sub jobs.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE mfactory_teams ADD COLUMN IF NOT EXISTS does text NOT NULL DEFAULT ''"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE mfactory_teams DROP COLUMN IF EXISTS does"))
