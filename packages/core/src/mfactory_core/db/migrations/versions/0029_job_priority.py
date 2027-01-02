"""How urgent a job is. Every job from before is ``normal``.

Revision ID: 0029
Revises: 0028
Create Date: 2027-01-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE mfactory_jobs ADD COLUMN IF NOT EXISTS priority text NOT NULL DEFAULT 'normal'"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE mfactory_jobs DROP COLUMN IF EXISTS priority"))
