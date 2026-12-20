"""Keep the cache tokens and the estimated cost of each run.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The cost is worked out when it is written and stored with the run, so a later change of a model's price does not
# rewrite what a run was said to cost. NULL: the model has no known price. The cache tokens are part of input_tokens.
_COLUMNS: tuple[str, ...] = ("cache_read_tokens integer", "cache_write_tokens integer", "cost_usd numeric(12, 6)")


def upgrade() -> None:
    for column in _COLUMNS:
        op.execute(sa.text(f"ALTER TABLE mfactory_job_runs ADD COLUMN IF NOT EXISTS {column}"))


def downgrade() -> None:
    for column in _COLUMNS:
        op.execute(sa.text(f"ALTER TABLE mfactory_job_runs DROP COLUMN IF EXISTS {column.split()[0]}"))
