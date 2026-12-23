"""The organization, its teams and users, their tracker accounts and their sign-ins.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# There is one organization, "default". account is what a tracker calls a person: a GitHub login in lower case, or a
# Jira account id. One account belongs to one user.
_UP: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS mfactory_orgs (
        id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        slug  text NOT NULL UNIQUE,
        name  text NOT NULL
    )
    """,
    "INSERT INTO mfactory_orgs (slug, name) VALUES ('default', 'Default') ON CONFLICT (slug) DO NOTHING",
    """
    CREATE TABLE IF NOT EXISTS mfactory_users (
        id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        org_id         bigint NOT NULL REFERENCES mfactory_orgs (id),
        username       text NOT NULL UNIQUE,
        name           text NOT NULL,
        password_hash  text NOT NULL,
        org_admin      boolean NOT NULL DEFAULT false,
        active         boolean NOT NULL DEFAULT true
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS mfactory_teams (
        id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        org_id         bigint NOT NULL REFERENCES mfactory_orgs (id),
        slug           text NOT NULL,
        name           text NOT NULL,
        slack_channel  text NOT NULL DEFAULT '',
        UNIQUE (org_id, slug)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS mfactory_team_members (
        team_id  bigint NOT NULL REFERENCES mfactory_teams (id) ON DELETE CASCADE,
        user_id  bigint NOT NULL REFERENCES mfactory_users (id) ON DELETE CASCADE,
        admin    boolean NOT NULL DEFAULT false,
        PRIMARY KEY (team_id, user_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS mfactory_user_accounts (
        user_id   bigint NOT NULL REFERENCES mfactory_users (id) ON DELETE CASCADE,
        provider  text NOT NULL,
        account   text NOT NULL,
        PRIMARY KEY (user_id, provider),
        UNIQUE (provider, account)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS mfactory_sessions (
        token_hash  text PRIMARY KEY,
        user_id     bigint NOT NULL REFERENCES mfactory_users (id) ON DELETE CASCADE,
        expires_at  timestamptz NOT NULL
    )
    """,
)
_DOWN: tuple[str, ...] = (
    "DROP TABLE IF EXISTS mfactory_sessions",
    "DROP TABLE IF EXISTS mfactory_user_accounts",
    "DROP TABLE IF EXISTS mfactory_team_members",
    "DROP TABLE IF EXISTS mfactory_teams",
    "DROP TABLE IF EXISTS mfactory_users",
    "DROP TABLE IF EXISTS mfactory_orgs",
)


def upgrade() -> None:
    for statement in _UP:
        op.execute(sa.text(statement))


def downgrade() -> None:
    for statement in _DOWN:
        op.execute(sa.text(statement))
