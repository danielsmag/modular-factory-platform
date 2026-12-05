"""Create the encrypted connections table.

Existing databases that already ran ``CREATE TABLE IF NOT EXISTS`` stay as they are. Alembic
records this revision either way.

Revision ID: 0001
Revises:
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CREATE: str = """
CREATE TABLE IF NOT EXISTS mfactory_connections (
    conn_id     text PRIMARY KEY,
    conn_type   text NOT NULL,
    description text NOT NULL DEFAULT '',
    secret      bytea NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
)
"""


def upgrade() -> None:
    op.execute(sa.text(_CREATE))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS mfactory_connections"))
