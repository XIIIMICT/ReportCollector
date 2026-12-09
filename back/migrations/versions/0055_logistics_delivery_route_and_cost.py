"""
Split the «Ставки» table into a delivery route and a delivery cost.

A route is one global record with a START period; it is shown in every later
period view and is never duplicated. Cost rows belong to the period in which
they were entered, are created only when a cost cell is first filled and are
removed when the last one is cleared. The old table had no production data, so
this migration deliberately drops it instead of converting rows.

Revision ID: 0055_logistics_delivery_route_and_cost
Revises: 0054_logistics_routepoints
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from src.config import get_settings

revision: str = "0055_logistics_delivery_route_and_cost"
down_revision: str | None = "0054_logistics_routepoints"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_EXTERNAL_TABLES = (
    "orgs",
    "countries",
    "transport_types",
    "vehicle_types",
    "transport_types_vehicle_types",
    "product_groups",
    "routepoints",
)
_PRICE_KIND = sa.Enum("INDICATIVE", "PRICE", name="logistics_price_kind", create_type=False)
_ROUTE_FKS = (
    ("l_delivery_routes_org_id_fkey", "org_id", "orgs"),
    ("l_delivery_routes_country_from_id_fkey", "country_from_id", "countries"),
    ("l_delivery_routes_country_to_id_fkey", "country_to_id", "countries"),
    ("l_delivery_routes_transport_type_id_fkey", "transport_type_id", "transport_types"),
    ("l_delivery_routes_vehicle_type_id_fkey", "vehicle_type_id", "vehicle_types"),
    ("l_delivery_routes_product_group_id_fkey", "product_group_id", "product_groups"),
    ("l_delivery_routes_origin_point_id_fkey", "origin_point_id", "routepoints"),
    ("l_delivery_routes_destination_point_id_fkey", "destination_point_id", "routepoints"),
)


def _require_external_tables() -> str:
    """Fail loudly when the corporate FK targets are absent, like 0035/0054."""
    schema = get_settings().logistics_dict_schema
    bind = op.get_bind()
    for table in _EXTERNAL_TABLES:
        exists = bind.execute(
            sa.text("SELECT to_regclass(:name) IS NOT NULL").bindparams(name=f"{schema}.{table}")
        ).scalar()
        if not exists:
            message = (
                "Для таблиц «Ставки» требуется внешняя схема "
                f"{schema}: не найдена {schema}.{table}. "
                "Загрузите справочники dict или укажите LOGISTICS_DICT_SCHEMA."
            )
            raise RuntimeError(message)
    return schema


def _create_route_table(schema: str) -> None:
    op.create_table(
        "l_delivery_routes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "period_date",
            sa.Date(),
            nullable=False,
            comment="Период добавления маршрута; первое число выбранного месяца",
        ),
        sa.Column("org_id", sa.Uuid(), nullable=False, comment="ID актива → dict.orgs.id"),
        sa.Column(
            "product_group_id",
            sa.Uuid(),
            nullable=True,
            comment="Номенклатурная группа → dict.product_groups.id",
        ),
        sa.Column("country_from_id", sa.Uuid(), nullable=False, comment="Страна отправления → dict.countries.id"),
        sa.Column("country_to_id", sa.Uuid(), nullable=False, comment="Страна назначения → dict.countries.id"),
        sa.Column(
            "transport_type_id",
            sa.Uuid(),
            nullable=False,
            comment="Тип транспортного средства → dict.transport_types.id",
        ),
        sa.Column(
            "vehicle_type_id",
            sa.Uuid(),
            nullable=True,
            comment="Тип подвижного состава → dict.vehicle_types.id; NULL — у типа транспортного средства нет соответствий",
        ),
        sa.Column("loading_tons", sa.Numeric(18, 2), nullable=False, comment="Загрузка в транспортное средство, т"),
        sa.Column(
            "price_kind",
            _PRICE_KIND,
            nullable=False,
            comment="Индикатив: INDICATIVE — индикатив, PRICE — прайс",
        ),
        sa.Column("origin_point_id", sa.Uuid(), nullable=True, comment="Пункт отправления (А) → dict.routepoints.id"),
        sa.Column(
            "destination_point_id",
            sa.Uuid(),
            nullable=True,
            comment="Пункт назначения (Б) → dict.routepoints.id",
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updater_user_id",
            sa.Uuid(),
            nullable=True,
            comment="ID автора последнего изменения записи → app_users.id",
        ),
        sa.ForeignKeyConstraint(["updater_user_id"], ["app_users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        comment="Логистика → Маршрут доставки: направление, транспорт и загрузка; одна строка на все периоды",
    )
    op.create_index("ix_l_delivery_routes_period", "l_delivery_routes", ["period_date"])
    op.create_index("ix_l_delivery_routes_period_org", "l_delivery_routes", ["period_date", "org_id"])
    for name, column, target in _ROUTE_FKS:
        op.create_foreign_key(
            name,
            "l_delivery_routes",
            target,
            [column],
            ["id"],
            referent_schema=schema,
            ondelete="RESTRICT",
        )


def _create_cost_table() -> None:
    op.create_table(
        "l_delivery_costs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("route_id", sa.Uuid(), nullable=False, comment="Маршрут доставки → l_delivery_routes.id"),
        sa.Column("period_date", sa.Date(), nullable=False, comment="Период внесения стоимости; первое число месяца"),
        sa.Column("freight_rate_rub", sa.Numeric(18, 2), nullable=True, comment="Ставка фрахта, руб./т"),
        sa.Column("freight_rate_usd", sa.Numeric(18, 2), nullable=True, comment="Ставка фрахта, дол./т"),
        sa.Column(
            "ppr_rate_rub",
            sa.Numeric(18, 2),
            nullable=True,
            comment="Ставка погрузочно-разгрузочных работ, руб./т",
        ),
        sa.Column(
            "ppr_rate_usd",
            sa.Numeric(18, 2),
            nullable=True,
            comment="Ставка погрузочно-разгрузочных работ, дол./т",
        ),
        sa.Column(
            "delivery_rate_rub",
            sa.Numeric(18, 2),
            nullable=True,
            comment="Отправка из пункта А до пункта Б, руб./т",
        ),
        sa.Column(
            "delivery_rate_usd",
            sa.Numeric(18, 2),
            nullable=True,
            comment="Отправка из пункта А до пункта Б, дол./т",
        ),
        sa.Column(
            "net_rate_rub",
            sa.Numeric(18, 2),
            nullable=True,
            comment="Ставка за 1 тонну нетто без НДС, руб./т; сумма трёх ставок выше (вычисляется сервером)",
        ),
        sa.Column("note", sa.Text(), nullable=True, comment="Примечание"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updater_user_id",
            sa.Uuid(),
            nullable=True,
            comment="ID автора последнего изменения записи → app_users.id",
        ),
        sa.ForeignKeyConstraint(["route_id"], ["l_delivery_routes.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["updater_user_id"], ["app_users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("route_id", "period_date", name="uq_l_delivery_costs_route_period"),
        comment="Логистика → Стоимость доставки: ставки маршрута в период внесения",
    )
    op.create_index("ix_l_delivery_costs_period", "l_delivery_costs", ["period_date"])


def upgrade() -> None:
    schema = _require_external_tables()
    op.drop_table("l_rates")
    _create_route_table(schema)
    _create_cost_table()


def downgrade() -> None:
    """Restore the pre-split empty `l_rates` shape for the roundtrip test."""
    schema = get_settings().logistics_dict_schema
    op.drop_table("l_delivery_costs")
    op.drop_table("l_delivery_routes")
    op.create_table(
        "l_rates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("period_date", sa.Date(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("product_group_id", sa.Uuid(), nullable=True),
        sa.Column("country_from_id", sa.Uuid(), nullable=False),
        sa.Column("country_to_id", sa.Uuid(), nullable=False),
        sa.Column("transport_type_id", sa.Uuid(), nullable=False),
        sa.Column("vehicle_type_id", sa.Uuid(), nullable=True),
        sa.Column("loading_tons", sa.Numeric(18, 2), nullable=False),
        sa.Column("freight_rate_rub", sa.Numeric(18, 2), nullable=False),
        sa.Column("freight_rate_usd", sa.Numeric(18, 2), nullable=False),
        sa.Column("ppr_rate_rub", sa.Numeric(18, 2), nullable=False),
        sa.Column("ppr_rate_usd", sa.Numeric(18, 2), nullable=False),
        sa.Column("delivery_rate_rub", sa.Numeric(18, 2), nullable=False),
        sa.Column("delivery_rate_usd", sa.Numeric(18, 2), nullable=False),
        sa.Column("net_rate_rub", sa.Numeric(18, 2), nullable=False),
        sa.Column("price_kind", _PRICE_KIND, nullable=False),
        sa.Column("origin_point_id", sa.Uuid(), nullable=True),
        sa.Column("destination_point_id", sa.Uuid(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updater_user_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(["updater_user_id"], ["app_users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_l_rates_period", "l_rates", ["period_date"])
    op.create_index("ix_l_rates_period_org", "l_rates", ["period_date", "org_id"])
    for name, column, target in (
        ("l_rates_org_id_fkey", "org_id", "orgs"),
        ("l_rates_country_from_id_fkey", "country_from_id", "countries"),
        ("l_rates_country_to_id_fkey", "country_to_id", "countries"),
        ("l_rates_transport_type_id_fkey", "transport_type_id", "transport_types"),
        ("l_rates_vehicle_type_id_fkey", "vehicle_type_id", "vehicle_types"),
        ("l_rates_product_group_id_fkey", "product_group_id", "product_groups"),
        ("l_rates_origin_point_id_fkey", "origin_point_id", "routepoints"),
        ("l_rates_destination_point_id_fkey", "destination_point_id", "routepoints"),
    ):
        op.create_foreign_key(
            name,
            "l_rates",
            target,
            [column],
            ["id"],
            referent_schema=schema,
            ondelete="RESTRICT",
        )
