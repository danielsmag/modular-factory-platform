"""The questions people have the planner answer on a schedule.

Revision ID: 0028
Revises: 0027
Create Date: 2027-01-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# ``tz`` of a message is the time zone of who asked. ``task_id`` and ``read_at`` are those of a scheduled question's
# answer. A deleted question leaves its answers, so task_id is no foreign key.
_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS mfactory_planner_tasks (
        id         bigserial PRIMARY KEY,
        username   text NOT NULL,
        question   text NOT NULL,
        every      text NOT NULL,
        at         text NOT NULL,
        weekday    integer NOT NULL DEFAULT 0,
        tz         text NOT NULL,
        enabled    boolean NOT NULL DEFAULT true,
        next_due   timestamptz NOT NULL,
        last_asked timestamptz,
        created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS mfactory_planner_tasks_due ON mfactory_planner_tasks (next_due) WHERE enabled",
    "ALTER TABLE mfactory_planner_messages ADD COLUMN IF NOT EXISTS tz text NOT NULL DEFAULT ''",
    "ALTER TABLE mfactory_planner_messages ADD COLUMN IF NOT EXISTS task_id bigint",
    "ALTER TABLE mfactory_planner_messages ADD COLUMN IF NOT EXISTS read_at timestamptz",
    """CREATE INDEX IF NOT EXISTS mfactory_planner_messages_task
    ON mfactory_planner_messages (task_id, id) WHERE task_id IS NOT NULL""",
)


def upgrade() -> None:
    for statement in _STATEMENTS:
        op.execute(sa.text(statement))


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM mfactory_planner_messages WHERE source = 'task'"))
    for column in ("tz", "task_id", "read_at"):
        op.execute(sa.text(f"ALTER TABLE mfactory_planner_messages DROP COLUMN IF EXISTS {column}"))
    op.execute(sa.text("DROP TABLE IF EXISTS mfactory_planner_tasks"))
