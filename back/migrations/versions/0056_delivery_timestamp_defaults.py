"""Restore server-side delivery timestamps."""

import sqlalchemy as sa
from alembic import op

revision = "0056_delivery_timestamp_defaults"
down_revision = "0055_logistics_delivery_route_and_cost"


def _set_defaults(default: sa.TextClause | None) -> None:
    for table in ("l_delivery_routes", "l_delivery_costs"):
        for column in ("created_at", "updated_at"):
            op.alter_column(table, column, server_default=default)


def upgrade() -> None:
    _set_defaults(sa.text("now()"))
    op.drop_index("ix_rm_report_snapshots_report_month", table_name="rm_report_snapshots", if_exists=True)
    op.drop_index("ix_rm_report_snapshot_report_month", table_name="rm_report_snapshots", if_exists=True)
    valid_work_code_index = op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM pg_index i "
            "WHERE i.indexrelid = to_regclass('uq_r_plan_rows_plan_work_or_repair_code') "
            "AND i.indrelid = to_regclass('r_plan_rows') AND i.indisvalid AND i.indisunique "
            "AND i.indpred IS NULL AND i.indnkeyatts = 2 "
            "AND pg_get_indexdef(i.indexrelid, 1, true) = 'plan_id' "
            "AND pg_get_indexdef(i.indexrelid, 2, true) = 'work_or_repair_code')"
        )
    )
    if valid_work_code_index:
        op.drop_index("ix_r_plan_rows_plan_work_or_repair_code", table_name="r_plan_rows")


def downgrade() -> None:
    _set_defaults(None)
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_r_plan_rows_plan_work_or_repair_code ON r_plan_rows (plan_id, work_or_repair_code)"
    )
    op.create_index("ix_rm_report_snapshots_report_month", "rm_report_snapshots", ["report_month"])
