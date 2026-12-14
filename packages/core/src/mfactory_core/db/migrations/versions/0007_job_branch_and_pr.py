"""Remember the branch, the pull request and the head commit of a job that builds.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A build commits to factory/<project>-<number> and opens a pull request for it, once. The job keeps all of it: the
# branch every later build and check works on, the pull request's number and address, and the commit the checks and the
# merge are pinned to. NULL for a job that has built nothing.


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            ALTER TABLE mfactory_jobs
                ADD COLUMN IF NOT EXISTS branch    text,
                ADD COLUMN IF NOT EXISTS head_sha  text,
                ADD COLUMN IF NOT EXISTS pr_number integer,
                ADD COLUMN IF NOT EXISTS pr_url    text
            """
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE mfactory_jobs DROP COLUMN IF EXISTS pr_url, DROP COLUMN IF EXISTS pr_number, "
            "DROP COLUMN IF EXISTS head_sha, DROP COLUMN IF EXISTS branch"
        )
    )
