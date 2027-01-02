"""The log of who changed users, teams, desks, tokens and connections.

Revision ID: 0032
Revises: 0031
Create Date: 2027-01-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# `username` and `target` are no references: the log outlives who and what it names.
_CREATE: str = """
CREATE TABLE IF NOT EXISTS mfactory_audit (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id    bigint NOT NULL REFERENCES mfactory_orgs (id),
    at        timestamptz NOT NULL DEFAULT now(),
    username  text NOT NULL DEFAULT '',
    via       text NOT NULL,
    action    text NOT NULL,
    target    text NOT NULL,
    detail    jsonb NOT NULL DEFAULT '{}'
)
"""


def upgrade() -> None:
    op.execute(sa.text(_CREATE))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS mfactory_audit"))
