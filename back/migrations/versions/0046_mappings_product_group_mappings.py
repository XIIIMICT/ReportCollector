"""
Create the «Мэппинги» project and its main table.

The project row is inserted idempotently so an installation that only runs
`just migrate` can open the new project. The main table references the
corporate `dict` schema by FOREIGN KEY: a physically deleted dictionary row is
refused, while a soft-deleted one stays valid and its label is marked in the
read model. The external tables are NEVER created by this migration — they
belong to the corporate database; `just seed-dev-dict` supplies demo versions
for local and CI use only.

The only domain constraint is the period order (`period_end > period_start`).
Uniqueness and non-overlap are deliberately not added yet.

Revision ID: 0046_mappings_product_group_mappings
Revises: 0045_l_rates_period_org_index
"""

from collections.abc import Sequence
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

from src.config import get_settings

revision: str = "0046_mappings_product_group_mappings"
down_revision: str | None = "0045_l_rates_period_org_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_EXTERNAL_TABLES = ("product_groups", "uom", "orgs")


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
                "Для таблицы «Мэппинги групп продукции» требуется внешняя схема "
                f"{schema}: не найдена {schema}.{table}. "
                "Загрузите справочники dict или укажите MAPPINGS_DICT_SCHEMA."
            )
            raise RuntimeError(message)
    return schema


def upgrade() -> None:
    op.execute(
        sa.text(
            "INSERT INTO projects (id, key, name, created_at) "
            "VALUES (:id, :key, :name, now()) "
            "ON CONFLICT (key) DO NOTHING"
        ).bindparams(id=uuid4(), key="mappings", name="Мэппинги")
    )
    schema = _require_external_tables()
    op.create_table(
        "m_product_group_mappings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_value", sa.Text(), nullable=False, comment="Пользовательское значение, заданное пользователем"),
        sa.Column(
            "product_group_id",
            sa.Uuid(),
            nullable=False,
            comment="ID группы продукции → dict.product_groups.id",
        ),
        sa.Column("uom_id", sa.Uuid(), nullable=False, comment="ID единицы измерения → dict.uom.id"),
        sa.Column("org_id", sa.Uuid(), nullable=False, comment="ID актива → dict.orgs.id"),
        sa.Column("period_start", sa.Date(), nullable=False, comment="Начало периода действия соответствия"),
        sa.Column(
            "period_end",
            sa.Date(),
            nullable=False,
            comment="Конец периода действия соответствия; всегда позже начала",
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updater_user_id",
            sa.Uuid(),
            nullable=True,
            comment="ID автора последнего изменения записи → app_users.id",
        ),
        sa.CheckConstraint("period_end > period_start", name="ck_m_product_group_mappings_period"),
        sa.ForeignKeyConstraint(["updater_user_id"], ["app_users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        comment=("Мэппинги → Соответствие пользовательских значений группам продукции, единицам измерения и активам"),
    )
    for name, column, target in (
        ("m_product_group_mappings_product_group_id_fkey", "product_group_id", "product_groups"),
        ("m_product_group_mappings_uom_id_fkey", "uom_id", "uom"),
        ("m_product_group_mappings_org_id_fkey", "org_id", "orgs"),
    ):
        op.create_foreign_key(
            name,
            "m_product_group_mappings",
            target,
            [column],
            ["id"],
            referent_schema=schema,
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    op.drop_table("m_product_group_mappings")
    op.execute("DELETE FROM projects WHERE key = 'mappings'")
