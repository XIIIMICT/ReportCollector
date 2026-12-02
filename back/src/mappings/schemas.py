"""HTTP DTOs of the «Мэппинги» project (generated into the frontend contract)."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from src.common.export import ExportColumnRequest  # noqa: TC001 — Pydantic needs the runtime model


class MappingsProductGroupRowRead(BaseModel):
    """One immutable `dict.product_groups` option."""

    id: str
    name: str


class MappingsUomRowRead(BaseModel):
    """One immutable `dict.uom` option."""

    id: str
    shortname: str


class MappingsOrgRowRead(BaseModel):
    """One immutable `dict.orgs` option (the same source as «Логистика»)."""

    id: str
    shortname: str
    fullname: str


class MappingsDictionaryRead[T](BaseModel):
    """
    Dictionary payload plus where it came from.

    ``external`` — rows read from the corporate `dict` schema; ``fallback`` —
    the table is absent and the grid shows the built-in demo values (the UI
    warns about it). An existing but empty table stays empty.
    """

    source: Literal["external", "fallback"]
    rows: list[T]


class ProductGroupMappingRowRead(BaseModel):
    """One mapping row; the reference labels are resolved from `dict` on read."""

    id: UUID
    userValue: str
    productGroupId: UUID
    productGroupName: str
    uomId: UUID
    uomShortname: str
    orgId: UUID
    orgShortname: str
    periodStart: date
    periodEnd: date
    createdAt: datetime
    updatedAt: datetime
    updatedBy: str


class ProductGroupMappingCreateRequest(BaseModel):
    """Insert a complete mapping row (the trailing draft row is completed locally)."""

    userValue: str = Field(min_length=1, max_length=512)
    productGroupId: UUID
    uomId: UUID
    orgId: UUID
    periodStart: date
    periodEnd: date


class ProductGroupMappingCellUpdate(BaseModel):
    """One editable cell; the service validates the field/value pair."""

    field: str
    value: object


class ProductGroupMappingViewRead(BaseModel):
    """The whole mapping table (it is not period-scoped)."""

    rows: list[ProductGroupMappingRowRead]


class MappingsExportViewRequest(BaseModel):
    """Excel export of a «Мэппинги» grid («вся» / «видимая»)."""

    section: Literal["mappingsRows", "mappingsProductGroups", "mappingsUom", "mappingsOrgs"]
    headerPinned: bool = True
    columns: list[ExportColumnRequest] = Field(min_length=1, max_length=64)
    rowIds: list[str] | None = None
    fileName: str = Field(min_length=1, max_length=255)
    valuesOnly: bool = True
