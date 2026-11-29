"""
Index the «Ставки» period view by its actual read scope.

Every rates read filters one month (`period_date`) and, for an asset worker or
the previous-month net lookup, a set of assets (`org_id`). The old single-column
`(period_date)` index forced a bitmap scan over the whole month before applying
the asset predicate; on a 100k-row probe this dropped from 0.77 ms to 0.05 ms
with the composite. The table is small in absolute terms, so the write cost of
one extra B-tree is negligible.

Revision ID: 0045_l_rates_period_org_index
Revises: 0044_logistics_usd_rates
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0045_l_rates_period_org_index"
down_revision: str | None = "0044_logistics_usd_rates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEX = "ix_l_rates_period_org"


def upgrade() -> None:
    op.create_index(_INDEX, "l_rates", ["period_date", "org_id"], unique=False)


def downgrade() -> None:
    op.drop_index(_INDEX, table_name="l_rates")
