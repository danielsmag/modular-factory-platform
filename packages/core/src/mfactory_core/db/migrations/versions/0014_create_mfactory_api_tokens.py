"""The API tokens of users, for scripts and MCP clients. A token is kept as its hash.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            CREATE TABLE IF NOT EXISTS mfactory_api_tokens (
                id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                user_id       bigint NOT NULL REFERENCES mfactory_users (id) ON DELETE CASCADE,
                name          text NOT NULL,
                token_hash    text NOT NULL UNIQUE,
                created_at    timestamptz NOT NULL DEFAULT now(),
                last_used_at  timestamptz
            )
            """
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS mfactory_api_tokens"))
