"""
Index the renovation plan's aggregate grouping key.

«Пообъектный план» builds virtual aggregate rows with one GROUP BY over
(process_position, inventory_number, work_category_id). The composite index
lets PostgreSQL scan the grouping columns directly instead of sorting 90k–300k
rows on every plan load.

Revision ID: 0051_plan_aggregate_group_index
Revises: 0050_product_producer_mappings
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0051_plan_aggregate_group_index"
down_revision: str | None = "0050_product_producer_mappings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_r_plan_rows_aggregate_group",
        "r_plan_rows",
        ["plan_id", "process_position", "inventory_number", "work_category_id"],
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index("ix_r_plan_rows_aggregate_group", table_name="r_plan_rows", if_exists=True)
