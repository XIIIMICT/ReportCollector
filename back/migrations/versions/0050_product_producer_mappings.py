"""
Create the second «Мэппинги» table: product → seller → real producer.

A product sold by one active (`reseller_id`) may actually be produced by
another active (`actual_producer_id`) over a period. The two actives must
differ, periods must not overlap for the same product + real producer, and the
business key is (product, real producer, period start, period end). `id` stays
the PK because journals, leases, REST and undo key on it.

Revision ID: 0050_product_producer_mappings
Revises: 0049_mapping_uom_optional
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from src.config import get_settings

revision: str = "0050_product_producer_mappings"
down_revision: str | None = "0049_mapping_uom_optional"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_EXTERNAL_TABLES = ("products", "orgs")


def _require_external_tables() -> str:
    """Fail loudly when the corporate dictionaries (the FK targets) are absent."""
    schema = get_settings().mappings_dict_schema
    bind = op.get_bind()
    for table in _EXTERNAL_TABLES:
        exists = bind.execute(
            sa.text("SELECT to_regclass(:name) IS NOT NULL").bindparams(name=f"{schema}.{table}")
        ).scalar()
        if not exists:
            message = (
                "Для таблицы «Мэппинги продуктов и производителей» требуется внешняя схема "
                f"{schema}: не найдена {schema}.{table}. "
                "Загрузите справочники dict или укажите MAPPINGS_DICT_SCHEMA."
            )
            raise RuntimeError(message)
    return schema


def upgrade() -> None:
    schema = _require_external_tables()
    op.create_table(
        "m_product_producer_mappings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "product_id",
            sa.Uuid(),
            nullable=False,
            comment="ID продукта → dict.products.id",
        ),
        sa.Column(
            "reseller_id",
            sa.Uuid(),
            nullable=False,
            comment="ID актива-продавца → dict.orgs.id",
        ),
        sa.Column(
            "actual_producer_id",
            sa.Uuid(),
            nullable=False,
            comment="ID реального производителя → dict.orgs.id; не равен продавцу",
        ),
        sa.Column("period_start", sa.Date(), nullable=False, comment="Начало периода действия соответствия"),
        sa.Column(
            "period_end",
            sa.Date(),
            nullable=False,
            comment="Конец периода действия соответствия; всегда позже начала",
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column(
            "updater_user_id",
            sa.Uuid(),
            nullable=True,
            comment="ID автора последнего изменения записи → app_users.id",
        ),
        sa.CheckConstraint("period_end > period_start", name="ck_m_product_producer_mappings_period"),
        sa.CheckConstraint(
            "reseller_id <> actual_producer_id",
            name="ck_m_product_producer_mappings_distinct_actives",
        ),
        sa.UniqueConstraint(
            "product_id",
            "actual_producer_id",
            "period_start",
            "period_end",
            name="uq_m_product_producer_mappings_product_producer_period",
        ),
        sa.ForeignKeyConstraint(["updater_user_id"], ["app_users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        comment=("Мэппинги → Соответствие продукта, продавца и реального производителя"),
    )
    for name, column, target in (
        ("m_product_producer_mappings_product_id_fkey", "product_id", "products"),
        ("m_product_producer_mappings_reseller_id_fkey", "reseller_id", "orgs"),
        ("m_product_producer_mappings_actual_producer_id_fkey", "actual_producer_id", "orgs"),
    ):
        op.create_foreign_key(
            name,
            "m_product_producer_mappings",
            target,
            [column],
            ["id"],
            referent_schema=schema,
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    op.drop_table("m_product_producer_mappings")
