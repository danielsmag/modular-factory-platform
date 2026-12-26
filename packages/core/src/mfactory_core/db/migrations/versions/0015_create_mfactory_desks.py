"""Job desks: their projects, teams and users.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A project is named by its id, as projects are declared in the home and not in the database.
_UP: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS mfactory_desks (
        id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        org_id   bigint NOT NULL REFERENCES mfactory_orgs (id),
        name     text NOT NULL,
        made_by  bigint REFERENCES mfactory_users (id) ON DELETE SET NULL,
        UNIQUE (org_id, name)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS mfactory_desk_projects (
        desk_id  bigint NOT NULL REFERENCES mfactory_desks (id) ON DELETE CASCADE,
        project  text NOT NULL,
        PRIMARY KEY (desk_id, project)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS mfactory_desk_teams (
        desk_id  bigint NOT NULL REFERENCES mfactory_desks (id) ON DELETE CASCADE,
        team_id  bigint NOT NULL REFERENCES mfactory_teams (id) ON DELETE CASCADE,
        PRIMARY KEY (desk_id, team_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS mfactory_desk_users (
        desk_id  bigint NOT NULL REFERENCES mfactory_desks (id) ON DELETE CASCADE,
        user_id  bigint NOT NULL REFERENCES mfactory_users (id) ON DELETE CASCADE,
        PRIMARY KEY (desk_id, user_id)
    )
    """,
)
_DOWN: tuple[str, ...] = (
    "DROP TABLE IF EXISTS mfactory_desk_users",
    "DROP TABLE IF EXISTS mfactory_desk_teams",
    "DROP TABLE IF EXISTS mfactory_desk_projects",
    "DROP TABLE IF EXISTS mfactory_desks",
)


def upgrade() -> None:
    for statement in _UP:
        op.execute(sa.text(statement))


def downgrade() -> None:
    for statement in _DOWN:
        op.execute(sa.text(statement))
