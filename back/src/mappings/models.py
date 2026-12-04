"""«Мэппинги» domain model: the product-group mapping table."""

from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Column, Date, DateTime, Text, UniqueConstraint, Uuid, text
from sqlmodel import Field, SQLModel

from src.auth.models import utc_now
from src.common.audit import UpdaterDisplay, configure_updater
from src.common.data_catalog import apply_table_comments


class ProductGroupMapping(UpdaterDisplay, table=True):
    """
    One row of «Мэппинги групп продукции».

    The three reference columns are plain UUIDs in the model: their FOREIGN KEYs
    live in the external `dict` schema and are created by the migration only
    (like `l_rates`). Display labels are resolved on read, never stored. The
    period check is the domain constraint; the business key is unique and
    period overlaps are rejected by the read model.
    """

    __tablename__ = "m_product_group_mappings"
    __table_args__ = (
        CheckConstraint("period_end > period_start", name="ck_m_product_group_mappings_period"),
        # `id` stays the PK (journals, leases, API and undo key on it); the
        # business identity of a mapping is this composite.
        UniqueConstraint(
            "user_value",
            "org_id",
            "period_start",
            "period_end",
            name="uq_m_product_group_mappings_user_org_period",
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_value: str = Field(sa_column=Column(Text, nullable=False))
    product_group_id: UUID = Field(sa_column=Column(Uuid, nullable=False))
    uom_id: UUID | None = Field(default=None, sa_column=Column(Uuid, nullable=True))
    org_id: UUID = Field(sa_column=Column(Uuid, nullable=False))
    period_start: date = Field(sa_column=Column(Date, nullable=False))
    period_end: date = Field(sa_column=Column(Date, nullable=False))
    created_at: datetime = Field(
        default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    )
    updated_at: datetime = Field(
        default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    )
    updater_user_id: UUID | None = Field(default=None, foreign_key="app_users.id", ondelete="SET NULL")


class ProductProducerMapping(UpdaterDisplay, table=True):
    """
    One row of «Мэппинги продуктов и производителей».

    The product and the two actives are external `dict` UUIDs: their FOREIGN
    KEYs are created by the migration only. Labels are resolved on read. The
    business key is product + real producer + period; a row may not name the
    same active as both seller and producer.
    """

    __tablename__ = "m_product_producer_mappings"
    __table_args__ = (
        CheckConstraint("period_end > period_start", name="ck_m_product_producer_mappings_period"),
        CheckConstraint(
            "reseller_id <> actual_producer_id",
            name="ck_m_product_producer_mappings_distinct_actives",
        ),
        UniqueConstraint(
            "product_id",
            "actual_producer_id",
            "period_start",
            "period_end",
            name="uq_m_product_producer_mappings_product_producer_period",
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    product_id: UUID = Field(sa_column=Column(Uuid, nullable=False))
    reseller_id: UUID = Field(sa_column=Column(Uuid, nullable=False))
    actual_producer_id: UUID = Field(sa_column=Column(Uuid, nullable=False))
    period_start: date = Field(sa_column=Column(Date, nullable=False))
    period_end: date = Field(sa_column=Column(Date, nullable=False))
    created_at: datetime = Field(
        default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    )
    updated_at: datetime = Field(
        default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    )
    updater_user_id: UUID | None = Field(default=None, foreign_key="app_users.id", ondelete="SET NULL")


apply_table_comments(SQLModel.metadata.tables[ProductGroupMapping.__tablename__])
configure_updater(ProductGroupMapping)
apply_table_comments(SQLModel.metadata.tables[ProductProducerMapping.__tablename__])
configure_updater(ProductProducerMapping)
