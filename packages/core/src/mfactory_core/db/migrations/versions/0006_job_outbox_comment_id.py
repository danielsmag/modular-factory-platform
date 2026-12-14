"""Keep GitHub's id for each comment the platform wrote.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A comment's id only grows: every comment written on the issue after the platform's question has a larger one, so the
# author's reply is "the first comment by the author with an id above it", with no clock to disagree. NULL for a comment
# written before this column existed.


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE mfactory_job_outbox ADD COLUMN IF NOT EXISTS comment_id bigint"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE mfactory_job_outbox DROP COLUMN IF EXISTS comment_id"))
