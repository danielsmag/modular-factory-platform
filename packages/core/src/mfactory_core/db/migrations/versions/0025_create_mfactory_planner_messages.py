"""What people ask the planner, and its answers.

Revision ID: 0025
Revises: 0024
Create Date: 2027-01-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# `conversation` is the id of its first message. The unique index allows one open message in each, also when two are
# sent at the same moment.
_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS mfactory_planner_messages (
        id                 bigserial PRIMARY KEY,
        conversation       bigint NOT NULL,
        username           text NOT NULL DEFAULT '',
        context            text NOT NULL DEFAULT '',
        question           text NOT NULL,
        asked_at           timestamptz NOT NULL DEFAULT now(),
        status             text NOT NULL DEFAULT 'waiting',
        worker             text,
        started_at         timestamptz,
        ended_at           timestamptz,
        answer             text NOT NULL DEFAULT '',
        error              text NOT NULL DEFAULT '',
        calls              jsonb NOT NULL DEFAULT '[]',
        model              text NOT NULL DEFAULT '',
        input_tokens       integer,
        output_tokens      integer,
        cache_read_tokens  integer,
        cache_write_tokens integer,
        cost_usd           numeric(12, 6)
    )
    """,
    "CREATE INDEX IF NOT EXISTS mfactory_planner_messages_user ON mfactory_planner_messages (username, asked_at)",
    "CREATE INDEX IF NOT EXISTS mfactory_planner_messages_talk ON mfactory_planner_messages (conversation, id)",
    """CREATE UNIQUE INDEX IF NOT EXISTS mfactory_planner_messages_one_open ON mfactory_planner_messages (conversation)
    WHERE status IN ('waiting', 'working')""",
    """CREATE INDEX IF NOT EXISTS mfactory_planner_messages_open ON mfactory_planner_messages (id)
    WHERE status IN ('waiting', 'working')""",
)


def upgrade() -> None:
    for statement in _STATEMENTS:
        op.execute(sa.text(statement))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS mfactory_planner_messages"))
