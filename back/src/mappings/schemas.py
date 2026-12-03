"""HTTP DTOs of the «Мэппинги» project (generated into the frontend contract)."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

from src.auth.models import ProjectRole  # noqa: TC001 — Pydantic resolves the enum at runtime
from src.common.export import ExportColumnRequest  # noqa: TC001 — Pydantic needs the runtime model


class MappingsProductGroupRowRead(BaseModel):
    """One immutable `dict.product_groups` option."""

    id: str
    code: str
    name: str
    # Parent group id from `dict.product_groups.parent_id`; null = root.
    parentId: str | None = None


class MappingsNomenclatureRowRead(BaseModel):
    """
    One row of the «Номенклатура» tree: a group or a product.

    Both entity types are projected into the same fields so the grid can sort
    «Наименование» by one column: `name` holds a group's `name` and a product's
    `fullname`. `parentId` is a group id for both types (a product hangs off
    its `product_group_id`); roots carry `null`.
    """

    id: str
    itemType: Literal["group", "product"]
    code: str
    name: str
    parentId: str | None = None
    uom: str | None = None


class MappingsProductRowRead(BaseModel):
    """One `dict.products` pair: a product group and one of its units."""

    productGroupId: str
    uomId: str


class MappingsUomRowRead(BaseModel):
    """One immutable `dict.uom` option."""

    id: str
    shortname: str


class MappingsOrgRowRead(BaseModel):
    """One immutable `dict.orgs` option — the «Актив» is its `prefix_ru`."""

    id: str
    prefixRu: str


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
    uomId: UUID | None
    uomShortname: str
    orgId: UUID
    orgPrefixRu: str
    periodStart: date
    periodEnd: date
    createdAt: datetime
    updatedAt: datetime
    updatedBy: str


class ProductGroupMappingCreateRequest(BaseModel):
    """Insert a complete mapping row (the trailing draft row is completed locally)."""

    userValue: str = Field(min_length=1, max_length=512)
    productGroupId: UUID
    uomId: UUID | None = None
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


class MappingsUserRowRead(BaseModel):
    """A project member. The project has only `admin` and `blocked` roles."""

    id: UUID
    email: str
    fullname: str
    role: ProjectRole
    createdAt: datetime
    updatedAt: datetime
    updatedBy: str


class MappingsUserCreateRequest(BaseModel):
    """Add an existing app user (or provision a new one) to the project."""

    email: EmailStr
    fullname: str | None = Field(default=None, max_length=255)

    role: Literal["admin", "blocked"] = "admin"


class MappingsUserUpdateRequest(BaseModel):
    """Change a member's display name and/or role."""

    fullname: str | None = Field(default=None, max_length=255)
    role: Literal["admin", "blocked"] | None = None


class MappingsExportViewRequest(BaseModel):
    """Excel export of a «Мэппинги» grid («вся» / «видимая»)."""

    section: Literal["mappingsRows", "mappingsProductGroups", "mappingsUom", "mappingsOrgs", "mappingsUsers"]
    headerPinned: bool = True
    columns: list[ExportColumnRequest] = Field(min_length=1, max_length=64)
    rowIds: list[str] | None = None
    fileName: str = Field(min_length=1, max_length=255)
    valuesOnly: bool = True
