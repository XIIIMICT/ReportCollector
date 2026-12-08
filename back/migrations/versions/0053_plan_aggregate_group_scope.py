"""
Widen the «пообъектный план» aggregate grouping index.

The virtual aggregate key used to be (process_position, inventory_number,
work_category_id). Rows of different assets or with different execution methods
(form position 19) were collapsed into one aggregate; the key now carries the
asset and `execution_method_id` as well, and the 0051 index must lead with the
same columns so the GROUP BY stays index-only on a 90k–300k plan.

Revision ID: 0053_plan_aggregate_group_scope
Revises: 0052_logistics_product_groups
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0053_plan_aggregate_group_scope"
down_revision: str | None = "0052_logistics_product_groups"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEX = "ix_r_plan_rows_aggregate_group"


def upgrade() -> None:
    op.drop_index(_INDEX, table_name="r_plan_rows", if_exists=True)
    op.create_index(
        _INDEX,
        "r_plan_rows",
        [
            "plan_id",
            "asset_id",
            "process_position",
            "inventory_number",
            "work_category_id",
            "execution_method_id",
        ],
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index(_INDEX, table_name="r_plan_rows", if_exists=True)
    op.create_index(
        _INDEX,
        "r_plan_rows",
        ["plan_id", "process_position", "inventory_number", "work_category_id"],
        if_not_exists=True,
    )
