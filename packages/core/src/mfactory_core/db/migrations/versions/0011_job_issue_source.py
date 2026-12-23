"""Remember which tracker a job's issue is in, so a Jira ticket can make a job too.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# An issue is named by its tracker and its key there: ("github", "12") or ("jira", "ABC-12"). Both are NULL for a job
# made by hand. Every job with an issue so far came from GitHub. issue_number stays, for GitHub issues only: the outbox
# reads it. The unique index moves to the new pair, so an issue or a ticket still gives a project one job, ever.
_UP: tuple[str, ...] = (
    """
    ALTER TABLE mfactory_jobs
        ADD COLUMN IF NOT EXISTS issue_source       text,
        ADD COLUMN IF NOT EXISTS issue_key          text,
        ADD COLUMN IF NOT EXISTS issue_author_name  text NOT NULL DEFAULT ''
    """,
    """
    UPDATE mfactory_jobs SET issue_source = 'github', issue_key = issue_number::text
    WHERE issue_number IS NOT NULL AND issue_key IS NULL
    """,
    "DROP INDEX IF EXISTS mfactory_jobs_project_issue",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS mfactory_jobs_project_issue
    ON mfactory_jobs (project, issue_source, issue_key)
    """,
)
# A job from a Jira ticket has no issue_number, so after a downgrade it reads as one made by hand.
_DOWN: tuple[str, ...] = (
    "DROP INDEX IF EXISTS mfactory_jobs_project_issue",
    "CREATE UNIQUE INDEX IF NOT EXISTS mfactory_jobs_project_issue ON mfactory_jobs (project, issue_number)",
    """
    ALTER TABLE mfactory_jobs DROP COLUMN IF EXISTS issue_author_name, DROP COLUMN IF EXISTS issue_key,
        DROP COLUMN IF EXISTS issue_source
    """,
)


def upgrade() -> None:
    for statement in _UP:
        op.execute(sa.text(statement))


def downgrade() -> None:
    for statement in _DOWN:
        op.execute(sa.text(statement))
