"""What the planner found in the open jobs, and who a message to it is from.

Revision ID: 0027
Revises: 0026
Create Date: 2027-01-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The unique index holds a pair once for each kind, whichever of the two jobs was named first: one that a person turned
# down is not found again.
_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE mfactory_planner_messages ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'chat'",
    """
    CREATE TABLE IF NOT EXISTS mfactory_planner_findings (
        id         bigserial PRIMARY KEY,
        kind       text NOT NULL,
        job_id     bigint NOT NULL,
        other_id   bigint NOT NULL,
        summary    text NOT NULL,
        evidence   jsonb NOT NULL DEFAULT '[]',
        status     text NOT NULL DEFAULT 'open',
        decided_by text NOT NULL DEFAULT '',
        decided_at timestamptz,
        found_at   timestamptz NOT NULL DEFAULT now()
    )
    """,
    """CREATE UNIQUE INDEX IF NOT EXISTS mfactory_planner_findings_pair
    ON mfactory_planner_findings (kind, LEAST(job_id, other_id), GREATEST(job_id, other_id))""",
)


def upgrade() -> None:
    for statement in _STATEMENTS:
        op.execute(sa.text(statement))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS mfactory_planner_findings"))
    op.execute(sa.text("DELETE FROM mfactory_planner_messages WHERE source <> 'chat'"))
    op.execute(sa.text("ALTER TABLE mfactory_planner_messages DROP COLUMN IF EXISTS source"))
