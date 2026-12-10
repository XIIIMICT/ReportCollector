"""Move mapping references from groups to products."""

import sqlalchemy as sa
from alembic import op

from src.config import get_settings
from src.external_dict import quote_schema

revision = "0057_product_mappings"
down_revision = "0056_delivery_timestamp_defaults"


def upgrade() -> None:
    schema = quote_schema(get_settings().mappings_dict_schema)
    op.add_column(
        "m_product_group_mappings",
        sa.Column("product_id", sa.Uuid(), nullable=True, comment="ID продукта → dict.products.id"),
    )
    op.execute(
        sa.text(
            "UPDATE m_product_group_mappings m SET product_id = "  # noqa: S608 — schema is validated
            f"(SELECT p.id FROM {schema}.products p WHERE p.product_group_id = m.product_group_id "
            "ORDER BY p.deleted_at NULLS FIRST, p.code, p.id LIMIT 1)"
        )
    )
    missing = op.get_bind().scalar(sa.text("SELECT count(*) FROM m_product_group_mappings WHERE product_id IS NULL"))
    if missing:
        message = f"Cannot migrate {missing} mappings: their groups have no product."
        raise RuntimeError(message)
    op.alter_column("m_product_group_mappings", "product_id", nullable=False)
    op.drop_constraint("m_product_group_mappings_product_group_id_fkey", "m_product_group_mappings", type_="foreignkey")
    op.drop_column("m_product_group_mappings", "product_group_id")
    op.rename_table("m_product_group_mappings", "m_product_mappings")
    op.execute(
        "COMMENT ON TABLE m_product_mappings IS 'Мэппинги → Соответствие пользовательских значений продуктам, единицам измерения и активам'"
    )
    op.create_foreign_key(
        "m_product_mappings_product_id_fkey",
        "m_product_mappings",
        "products",
        ["product_id"],
        ["id"],
        referent_schema=get_settings().mappings_dict_schema,
        ondelete="RESTRICT",
    )
    op.execute(
        "ALTER TABLE m_product_mappings RENAME CONSTRAINT ck_m_product_group_mappings_period TO ck_m_product_mappings_period"
    )
    op.execute(
        "ALTER TABLE m_product_mappings RENAME CONSTRAINT uq_m_product_group_mappings_user_org_period TO uq_m_product_mappings_user_org_period"
    )
    op.execute("DELETE FROM collab_edit_stacks WHERE scope = 'mappingsRows/' OR scope = 'mappingsRows'")
    op.execute("DELETE FROM collab_cell_states WHERE key LIKE 'm_product_group_mappings/%'")
    op.execute("DELETE FROM collab_outbox WHERE room LIKE 'rm:mappings:mappingsRows:%'")


def downgrade() -> None:
    schema = quote_schema(get_settings().mappings_dict_schema)
    op.add_column("m_product_mappings", sa.Column("product_group_id", sa.Uuid(), nullable=True))
    op.execute(
        sa.text(
            "UPDATE m_product_mappings m SET product_group_id = "  # noqa: S608 — schema is validated
            f"(SELECT p.product_group_id FROM {schema}.products p WHERE p.id = m.product_id)"
        )
    )
    missing = op.get_bind().scalar(sa.text("SELECT count(*) FROM m_product_mappings WHERE product_group_id IS NULL"))
    if missing:
        message = f"Cannot restore groups for {missing} mappings."
        raise RuntimeError(message)
    op.alter_column("m_product_mappings", "product_group_id", nullable=False)
    op.drop_constraint("m_product_mappings_product_id_fkey", "m_product_mappings", type_="foreignkey")
    op.drop_column("m_product_mappings", "product_id")
    op.execute(
        "ALTER TABLE m_product_mappings RENAME CONSTRAINT ck_m_product_mappings_period TO ck_m_product_group_mappings_period"
    )
    op.execute(
        "ALTER TABLE m_product_mappings RENAME CONSTRAINT uq_m_product_mappings_user_org_period TO uq_m_product_group_mappings_user_org_period"
    )
    op.rename_table("m_product_mappings", "m_product_group_mappings")
    op.create_foreign_key(
        "m_product_group_mappings_product_group_id_fkey",
        "m_product_group_mappings",
        "product_groups",
        ["product_group_id"],
        ["id"],
        referent_schema=get_settings().mappings_dict_schema,
        ondelete="RESTRICT",
    )
