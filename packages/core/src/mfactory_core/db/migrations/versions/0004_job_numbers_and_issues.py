"""Number jobs within each project, and remember the GitHub issue a job came from.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A job's number is its place in its project: `hello-world #3`. mfactory_job_numbers holds the last one given, so a
# number is never given twice even after jobs are deleted. Jobs that exist are numbered by id within their project.
# An issue gives at most one job, ever: the unique index on (project, issue_number) is what makes a second poll,
# or a second scheduler, create nothing (NULLs never collide, so jobs made by hand are not held to it).
_STATEMENTS: tuple[str, ...] = (
    """
    ALTER TABLE mfactory_jobs
        ADD COLUMN IF NOT EXISTS number        integer,
        ADD COLUMN IF NOT EXISTS issue_number  integer,
        ADD COLUMN IF NOT EXISTS issue_url     text,
        ADD COLUMN IF NOT EXISTS issue_author  text
    """,
    """
    UPDATE mfactory_jobs AS j SET number = n.rank
    FROM (SELECT id, row_number() OVER (PARTITION BY project ORDER BY id) AS rank FROM mfactory_jobs) AS n
    WHERE j.id = n.id AND j.number IS NULL
    """,
    "ALTER TABLE mfactory_jobs ALTER COLUMN number SET NOT NULL",
    "CREATE TABLE IF NOT EXISTS mfactory_job_numbers (project text PRIMARY KEY, last integer NOT NULL)",
    """
    INSERT INTO mfactory_job_numbers (project, last)
    SELECT project, max(number) FROM mfactory_jobs GROUP BY project
    ON CONFLICT (project) DO UPDATE SET last = greatest(mfactory_job_numbers.last, excluded.last)
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS mfactory_jobs_project_number ON mfactory_jobs (project, number)",
    "CREATE UNIQUE INDEX IF NOT EXISTS mfactory_jobs_project_issue ON mfactory_jobs (project, issue_number)",
)


def upgrade() -> None:
    for statement in _STATEMENTS:
        op.execute(sa.text(statement))


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS mfactory_jobs_project_issue"))
    op.execute(sa.text("DROP INDEX IF EXISTS mfactory_jobs_project_number"))
    op.execute(sa.text("DROP TABLE IF EXISTS mfactory_job_numbers"))
    op.execute(
        sa.text(
            "ALTER TABLE mfactory_jobs DROP COLUMN IF EXISTS issue_author, DROP COLUMN IF EXISTS issue_url, "
            "DROP COLUMN IF EXISTS issue_number, DROP COLUMN IF EXISTS number"
        )
    )
