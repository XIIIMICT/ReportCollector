"""«Мэппинги» domain model: the product-group mapping table."""

from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Column, Date, DateTime, Text, Uuid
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
    period check is the only domain constraint for now; uniqueness and
    non-overlap are deliberately not enforced yet.
    """

    __tablename__ = "m_product_group_mappings"
    __table_args__ = (CheckConstraint("period_end > period_start", name="ck_m_product_group_mappings_period"),)

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_value: str = Field(sa_column=Column(Text, nullable=False))
    product_group_id: UUID = Field(sa_column=Column(Uuid, nullable=False))
    uom_id: UUID = Field(sa_column=Column(Uuid, nullable=False))
    org_id: UUID = Field(sa_column=Column(Uuid, nullable=False))
    period_start: date = Field(sa_column=Column(Date, nullable=False))
    period_end: date = Field(sa_column=Column(Date, nullable=False))
    created_at: datetime = Field(default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False))
    updated_at: datetime = Field(default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False))
    updater_user_id: UUID | None = Field(default=None, foreign_key="app_users.id", ondelete="SET NULL")


apply_table_comments(SQLModel.metadata.tables[ProductGroupMapping.__tablename__])
configure_updater(ProductGroupMapping)
