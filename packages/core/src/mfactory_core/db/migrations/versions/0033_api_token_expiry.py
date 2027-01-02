"""When an API token ends. Every token from before has no end.

Revision ID: 0033
Revises: 0032
Create Date: 2027-01-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE mfactory_api_tokens ADD COLUMN IF NOT EXISTS expires_at timestamptz"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE mfactory_api_tokens DROP COLUMN IF EXISTS expires_at"))
