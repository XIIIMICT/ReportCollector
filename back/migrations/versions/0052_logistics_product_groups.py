"""
Move the «Ставки» product to a `dict.product_groups` reference.

`l_rates.product` was a nullable placeholder always written as NULL. It becomes
a UUID reference with a FOREIGN KEY into `dict.product_groups`, whose
`is_hazardous`/`tariff_class` now drive the computed «Опасный»/«ЕТСНГ» cells.
The application-owned «Класс опасности» dictionary is retired along with the
stored `hazard_class_value` column: a soft-deleted product group keeps its
«УДАЛЕНО: …» label exactly like the other rate references.

Revision ID: 0052_logistics_product_groups
Revises: 0051_plan_aggregate_group_index
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from src.config import get_settings

revision: str = "0052_logistics_product_groups"
down_revision: str | None = "0051_plan_aggregate_group_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FK_PRODUCT_GROUP = "l_rates_product_group_id_fkey"
_FK_HAZARD = "l_rates_hazard_class_value_fkey"


def _require_product_groups() -> str:
    """Require the FK target to exist; fail loudly like 0035/0046."""
    schema = get_settings().logistics_dict_schema
    exists = (
        op.get_bind()
        .execute(sa.text("SELECT to_regclass(:name) IS NOT NULL").bindparams(name=f"{schema}.product_groups"))
        .scalar()
    )
    if not exists:
        message = (
            "Для колонки «Номенклатурная группа» требуется внешняя таблица "
            f"{schema}.product_groups. Загрузите справочники dict или укажите "
            "LOGISTICS_DICT_SCHEMA."
        )
        raise RuntimeError(message)
    return schema


def _hazard_table() -> sa.TableClause:
    return sa.table(
        "l_hazard_classes",
        sa.column("value", sa.Integer),
        sa.column("name", sa.Text),
    )


def upgrade() -> None:
    schema = _require_product_groups()
    op.add_column(
        "l_rates",
        sa.Column(
            "product_group_id",
            sa.Uuid(),
            nullable=True,
            comment="Номенклатурная группа → dict.product_groups.id",
        ),
    )
    # The old placeholder was always NULL in our data, but an operator may have
    # filled it with a group name or code: keep those rows attached to a group.
    op.execute(
        sa.text(
            f"UPDATE l_rates r SET product_group_id = g.id FROM {schema}.product_groups g "  # noqa: S608 — schema is a trusted setting
            "WHERE r.product_group_id IS NULL AND (r.product = g.name OR r.product = g.code)"
        )
    )
    op.drop_constraint(_FK_HAZARD, "l_rates", type_="foreignkey")
    op.drop_column("l_rates", "hazard_class_value")
    op.drop_column("l_rates", "product")
    op.create_foreign_key(
        _FK_PRODUCT_GROUP,
        "l_rates",
        "product_groups",
        ["product_group_id"],
        ["id"],
        referent_schema=schema,
        ondelete="RESTRICT",
    )
    op.drop_table("l_hazard_classes")


def downgrade() -> None:
    schema = get_settings().logistics_dict_schema
    op.drop_constraint(_FK_PRODUCT_GROUP, "l_rates", type_="foreignkey")
    op.create_table(
        "l_hazard_classes",
        sa.Column("value", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("value"),
        comment="Логистика → Справочник классов опасности от 1 до 9",
    )
    op.bulk_insert(_hazard_table(), [{"value": value, "name": f"{value} класс"} for value in range(1, 10)])
    op.add_column(
        "l_rates",
        sa.Column(
            "hazard_class_value",
            sa.Integer(),
            nullable=True,
            comment="Класс опасности → l_hazard_classes.value; NULL — груз не опасный",
        ),
    )
    op.add_column(
        "l_rates",
        sa.Column("product", sa.Text(), nullable=True, comment="Продукт (плейсхолдер)"),
    )
    op.create_foreign_key(
        _FK_HAZARD, "l_rates", "l_hazard_classes", ["hazard_class_value"], ["value"], ondelete="RESTRICT"
    )
    op.execute(
        sa.text(
            f"UPDATE l_rates r SET product = g.name FROM {schema}.product_groups g "  # noqa: S608 — schema is a trusted setting
            "WHERE r.product IS NULL AND r.product_group_id = g.id"
        )
    )
    op.drop_column("l_rates", "product_group_id")
