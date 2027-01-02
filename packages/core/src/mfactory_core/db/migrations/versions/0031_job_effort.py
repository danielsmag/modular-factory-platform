"""How hard a job's agents think. Every job from before leaves it to the model.

Revision ID: 0031
Revises: 0030
Create Date: 2027-01-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE mfactory_jobs ADD COLUMN IF NOT EXISTS effort text NOT NULL DEFAULT 'default'"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE mfactory_jobs DROP COLUMN IF EXISTS effort"))
