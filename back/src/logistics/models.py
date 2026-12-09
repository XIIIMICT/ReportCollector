"""«Логистика» domain models and enums used by the main table."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy import Enum as SAEnum
from sqlmodel import Field, SQLModel

from src.auth.models import utc_now
from src.common.audit import UpdaterDisplay, configure_updater
from src.common.data_catalog import apply_table_comments


class LogisticsPriceKind(StrEnum):
    """
    The nature of a price in the «Логистика» main table.

    ``INDICATIVE`` is an indicative (estimate) price; ``PRICE`` is the firm
    price the shipment is actually billed at. The DB type is
    ``logistics_price_kind`` (migration 0032), so a future main-table column
    can reference the same enum the API exposes.
    """

    INDICATIVE = "INDICATIVE"
    PRICE = "PRICE"


LOGISTICS_PRICE_KIND = SAEnum(
    LogisticsPriceKind,
    name="logistics_price_kind",
    values_callable=lambda enum: [item.value for item in enum],
)


class LogisticsDeliveryRoute(UpdaterDisplay, table=True):
    """
    The left part of a «Ставка» row: the delivery route.

    A route is ONE global record stamped with the period in which it was added.
    It is shown in every period view whose month is >= that start period, and
    its fields are read-only from then on. The cost half lives in
    `LogisticsDeliveryCost`, keyed by (route, viewed period); an empty cost
    cell simply means no cost row exists for that period yet.
    """

    __tablename__ = "l_delivery_routes"
    __table_args__ = (
        Index("ix_l_delivery_routes_period", "period_date"),
        Index("ix_l_delivery_routes_period_org", "period_date", "org_id"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    period_date: date = Field(sa_column=Column(Date, nullable=False))
    # External references: the DB has FKs to the corporate `dict` schema
    # (migration 0055); the model stays plain UUIDs so the metadata can be
    # compared/created without the external tables.
    org_id: UUID = Field(sa_column=Column(Uuid, nullable=False))
    product_group_id: UUID | None = Field(
        default=None,
        sa_column=Column(Uuid, nullable=True, comment="Номенклатурная группа → dict.product_groups.id"),
    )
    country_from_id: UUID = Field(sa_column=Column(Uuid, nullable=False))
    country_to_id: UUID = Field(sa_column=Column(Uuid, nullable=False))
    transport_type_id: UUID = Field(sa_column=Column(Uuid, nullable=False))
    vehicle_type_id: UUID | None = Field(default=None, sa_column=Column(Uuid, nullable=True))
    loading_tons: Decimal = Field(sa_column=Column(Numeric(18, 2), nullable=False))
    price_kind: LogisticsPriceKind = Field(sa_column=Column(LOGISTICS_PRICE_KIND, nullable=False))
    origin_point_id: UUID | None = Field(
        default=None,
        sa_column=Column(Uuid, nullable=True, comment="Пункт отправления (А) → dict.routepoints.id"),
    )
    destination_point_id: UUID | None = Field(
        default=None,
        sa_column=Column(Uuid, nullable=True, comment="Пункт назначения (Б) → dict.routepoints.id"),
    )
    created_at: datetime = Field(
        default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    )
    updated_at: datetime = Field(
        default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    )
    updater_user_id: UUID | None = Field(default=None, foreign_key="app_users.id", ondelete="SET NULL")


class LogisticsDeliveryCost(UpdaterDisplay, table=True):
    """
    The right part of a «Ставка» row: the cost of one route in one period.

    Cost records are created lazily — only when a cost cell is first filled —
    and removed when every cost cell is cleared again. The FK is RESTRICT, so a
    route with any cost record in any period cannot be deleted.
    """

    __tablename__ = "l_delivery_costs"
    __table_args__ = (
        UniqueConstraint("route_id", "period_date", name="uq_l_delivery_costs_route_period"),
        ForeignKeyConstraint(
            ["route_id"],
            ["l_delivery_routes.id"],
            ondelete="RESTRICT",
            name="fk_l_delivery_costs_route",
        ),
        Index("ix_l_delivery_costs_period", "period_date"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    route_id: UUID = Field(sa_column=Column(Uuid, nullable=False))
    period_date: date = Field(sa_column=Column(Date, nullable=False))
    freight_rate_rub: Decimal | None = Field(default=None, sa_column=Column(Numeric(18, 2), nullable=True))
    # The client may type either currency; the server recomputes and persists
    # BOTH from the entered one, using the USD rate of THIS period.
    freight_rate_usd: Decimal | None = Field(default=None, sa_column=Column(Numeric(18, 2), nullable=True))
    ppr_rate_rub: Decimal | None = Field(default=None, sa_column=Column(Numeric(18, 2), nullable=True))
    ppr_rate_usd: Decimal | None = Field(default=None, sa_column=Column(Numeric(18, 2), nullable=True))
    delivery_rate_rub: Decimal | None = Field(default=None, sa_column=Column(Numeric(18, 2), nullable=True))
    delivery_rate_usd: Decimal | None = Field(default=None, sa_column=Column(Numeric(18, 2), nullable=True))
    net_rate_rub: Decimal | None = Field(default=None, sa_column=Column(Numeric(18, 2), nullable=True))
    note: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    created_at: datetime = Field(
        default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    )
    updated_at: datetime = Field(
        default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    )
    updater_user_id: UUID | None = Field(default=None, foreign_key="app_users.id", ondelete="SET NULL")


# Kept as an alias so the collaboration/journal code can refer to the single
# canonical grid-row table while the physical table is now the route half.
LogisticsRate = LogisticsDeliveryRoute


class LogisticsUserAsset(UpdaterDisplay, table=True):
    """
    An asset (a `dict.orgs` row) granted to a «Работник на активе».

    The worker sees only the rates of these assets and may add/edit rows for
    them; the admin manages the grants from «Пользователи». A worker without a
    single grant is equivalent to a blocked member.
    """

    __tablename__ = "l_user_assets"
    __table_args__ = (UniqueConstraint("user_id", "org_id", name="l_user_assets_user_org_key"),)

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(sa_column=Column(ForeignKey("app_users.id", ondelete="CASCADE"), nullable=False, index=True))
    # External reference (FK to `dict.orgs` in migration 0037); plain UUID here
    # so the metadata builds without the corporate schema.
    org_id: UUID = Field(sa_column=Column(Uuid, nullable=False))
    created_at: datetime = Field(
        default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    )
    updated_at: datetime = Field(
        default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    )
    updater_user_id: UUID | None = Field(default=None, foreign_key="app_users.id", ondelete="SET NULL")


for _model in (LogisticsDeliveryRoute, LogisticsDeliveryCost, LogisticsUserAsset):
    apply_table_comments(SQLModel.metadata.tables[_model.__tablename__])
    if "updater_user_id" in _model.model_fields:
        configure_updater(_model)
