"""Create the agent deployments and eval runs tables.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Runs first: a deployment points at the eval run that vouched for it.
_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS mfactory_eval_runs (
        id            bigserial PRIMARY KEY,
        agent         text NOT NULL,
        content_hash  text NOT NULL,
        model         text NOT NULL,
        passed        integer NOT NULL,
        total         integer NOT NULL,
        pass_rate     double precision NOT NULL,
        required_rate double precision NOT NULL,
        cases         jsonb NOT NULL,
        source        text NOT NULL,
        started_at    timestamptz NOT NULL,
        seconds       double precision NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS mfactory_eval_runs_agent ON mfactory_eval_runs (agent, started_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS mfactory_agent_deployments (
        id           bigserial PRIMARY KEY,
        name         text NOT NULL,
        version      integer NOT NULL,
        content_hash text NOT NULL,
        spec         jsonb NOT NULL,
        files        jsonb NOT NULL,
        eval_run_id  bigint REFERENCES mfactory_eval_runs (id),
        deployed_at  timestamptz NOT NULL DEFAULT now(),
        UNIQUE (name, version)
    )
    """,
)


def upgrade() -> None:
    for statement in _STATEMENTS:
        op.execute(sa.text(statement))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS mfactory_agent_deployments"))
    op.execute(sa.text("DROP TABLE IF EXISTS mfactory_eval_runs"))
