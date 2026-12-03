"""
Make the mapping unit of measure optional.

A product group may have no `dict.products` pairs, in which case the unit
cannot be chosen; the cell stays empty and carries a hint instead of blocking
the whole row.

Revision ID: 0049_mapping_uom_optional
Revises: 0048_mapping_scope_by_org
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0049_mapping_uom_optional"
down_revision: str | None = "0048_mapping_scope_by_org"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "m_product_group_mappings",
        "uom_id",
        existing_type=sa.Uuid(),
        nullable=True,
    )


def downgrade() -> None:
    # Only safe on a DB with no NULL units; otherwise PostgreSQL refuses.
    op.alter_column(
        "m_product_group_mappings",
        "uom_id",
        existing_type=sa.Uuid(),
        nullable=False,
    )
