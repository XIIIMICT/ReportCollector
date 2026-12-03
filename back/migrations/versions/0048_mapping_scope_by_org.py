"""
Move the mapping business key from product group to organization.

A mapping is keyed by the user's own value, the ACTIVE ASSET (org_id) and the
period — not by the reference product group. The read model's overlap check
uses the same key. `id` remains the PK for journals, leases and REST.

Revision ID: 0048_mapping_scope_by_org
Revises: 0047_timestamps_default_and_mapping_scope
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0048_mapping_scope_by_org"
down_revision: str | None = "0047_timestamps_default_and_mapping_scope"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("uq_m_product_group_mappings_scope", "m_product_group_mappings", type_="unique")
    op.create_unique_constraint(
        "uq_m_product_group_mappings_user_org_period",
        "m_product_group_mappings",
        ["user_value", "org_id", "period_start", "period_end"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_m_product_group_mappings_user_org_period", "m_product_group_mappings", type_="unique")
    op.create_unique_constraint(
        "uq_m_product_group_mappings_scope",
        "m_product_group_mappings",
        ["user_value", "product_group_id", "period_start", "period_end"],
    )
