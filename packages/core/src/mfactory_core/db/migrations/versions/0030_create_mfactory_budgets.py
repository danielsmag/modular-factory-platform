"""How many dollars a month a project, or the whole organization, may spend on models.

Revision ID: 0030
Revises: 0029
Create Date: 2027-01-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A row is never changed: the newest of a project is its cap, and the older ones say who set what before. `project` is
# '' for the organization's own cap, and `monthly_usd` is NULL when the cap was removed. The other indexes serve the sum
# of a month's costs, which is made before each run.
_UP: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS mfactory_budgets (
        id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        org_id       bigint NOT NULL REFERENCES mfactory_orgs (id),
        project      text NOT NULL DEFAULT '',
        monthly_usd  numeric(12, 2),
        set_by       text NOT NULL DEFAULT '',
        via          text NOT NULL DEFAULT 'page',
        set_at       timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS mfactory_budgets_project ON mfactory_budgets (project, id)",
    "CREATE INDEX IF NOT EXISTS mfactory_job_runs_started ON mfactory_job_runs (started_at)",
    "CREATE INDEX IF NOT EXISTS mfactory_job_questions_started ON mfactory_job_questions (started_at)",
    "CREATE INDEX IF NOT EXISTS mfactory_planner_messages_started ON mfactory_planner_messages (started_at)",
)
_DOWN: tuple[str, ...] = (
    "DROP INDEX IF EXISTS mfactory_planner_messages_started",
    "DROP INDEX IF EXISTS mfactory_job_questions_started",
    "DROP INDEX IF EXISTS mfactory_job_runs_started",
    "DROP TABLE IF EXISTS mfactory_budgets",
)


def upgrade() -> None:
    for statement in _UP:
        op.execute(sa.text(statement))


def downgrade() -> None:
    for statement in _DOWN:
        op.execute(sa.text(statement))
