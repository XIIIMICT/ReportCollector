"""
Give every audit timestamp a database default and scope mappings uniquely.

The Python-side `default_factory` covers rows created through the ORM, but
bulk SQL, seeds and manual operator inserts must not have to remember to set
`created_at`/`updated_at`. A `server_default=now()` makes the column self-filling
everywhere. `id` stays the PK of the mapping table (journals, leases, REST and
undo key on it); the business key gets its own UNIQUE constraint.

Revision ID: 0047_timestamps_default_and_mapping_scope
Revises: 0046_mappings_product_group_mappings
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0047_timestamps_default_and_mapping_scope"
down_revision: str | None = "0046_mappings_product_group_mappings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TIMESTAMP_COLUMNS: tuple[tuple[str, str], ...] = (
    ("app_users", "created_at"),
    ("app_users", "updated_at"),
    ("data_jobs", "created_at"),
    ("kppk_markets", "created_at"),
    ("kppk_markets", "updated_at"),
    ("kppk_org_products", "created_at"),
    ("kppk_org_products", "updated_at"),
    ("kppk_orgs", "created_at"),
    ("kppk_orgs", "updated_at"),
    ("kppk_products", "created_at"),
    ("kppk_products", "updated_at"),
    ("kppk_raws", "created_at"),
    ("kppk_raws", "updated_at"),
    ("l_rates", "created_at"),
    ("l_rates", "updated_at"),
    ("l_user_assets", "created_at"),
    ("l_user_assets", "updated_at"),
    ("m_product_group_mappings", "created_at"),
    ("m_product_group_mappings", "updated_at"),
    ("projects", "created_at"),
    ("r_assets", "created_at"),
    ("r_assets", "updated_at"),
    ("r_plan_rows", "created_at"),
    ("r_plan_rows", "updated_at"),
    ("r_plans", "created_at"),
    ("r_plans", "updated_at"),
    ("r_reference_values", "created_at"),
    ("r_reference_values", "updated_at"),
    ("r_user_assets", "created_at"),
    ("r_user_roles", "created_at"),
    ("r_user_roles", "updated_at"),
    ("rm_asset_raw_materials", "created_at"),
    ("rm_asset_raw_materials", "updated_at"),
    ("rm_assets", "created_at"),
    ("rm_assets", "updated_at"),
    ("rm_delivery_bases", "created_at"),
    ("rm_delivery_bases", "updated_at"),
    ("rm_material_movements", "created_at"),
    ("rm_material_movements", "updated_at"),
    ("rm_movement_periods", "created_at"),
    ("rm_raw_material_prices", "created_at"),
    ("rm_raw_material_prices", "updated_at"),
    ("rm_raw_materials", "created_at"),
    ("rm_raw_materials", "updated_at"),
    ("rm_user_assets", "created_at"),
    ("user_roles", "created_at"),
    ("user_roles", "updated_at"),
)


def upgrade() -> None:
    for table, column in TIMESTAMP_COLUMNS:
        op.alter_column(
            table,
            column,
            existing_type=sa.DateTime(timezone=True),
            existing_nullable=False,
            server_default=sa.text("now()"),
        )
    op.create_unique_constraint(
        "uq_m_product_group_mappings_scope",
        "m_product_group_mappings",
        ["user_value", "product_group_id", "period_start", "period_end"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_m_product_group_mappings_scope", "m_product_group_mappings", type_="unique")
    for table, column in TIMESTAMP_COLUMNS:
        op.alter_column(
            table,
            column,
            existing_type=sa.DateTime(timezone=True),
            existing_nullable=False,
            server_default=None,
        )
