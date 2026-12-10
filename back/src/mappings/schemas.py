"""HTTP DTOs of the «Мэппинги» project (generated into the frontend contract)."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

from src.auth.models import ProjectRole  # noqa: TC001 — Pydantic resolves the enum at runtime
from src.common.export import ExportColumnRequest  # noqa: TC001 — Pydantic needs the runtime model


class DictServiceFields(BaseModel):
    """Audit columns shared by every external `dict` row (never edited here)."""

    createdAt: datetime | None = None
    updatedAt: datetime | None = None
    updatedBy: str = ""


class MappingsProductGroupRowRead(DictServiceFields):
    """One immutable `dict.product_groups` option."""

    id: str
    code: str
    name: str
    # Corporate `dict.product_groups` flags read by the logistics rates grid:
    # `isHazardous` drives «Опасный», `tariffNomenclature` drives «ЕТСНГ».
    isHazardous: bool = False
    tariffNomenclature: str = ""
    # Parent group id from `dict.product_groups.parent_id`; null = root.
    parentId: str | None = None


class NomenclatureRowRead(DictServiceFields):
    """
    One row of the «Номенклатура» tree: a group or a product.

    Both entity types are projected into the same fields so the grid can sort
    «Наименование» by one column: `name` holds a group's `name` and a product's
    `fullname`. `parentId` is a group id for both types (a product hangs off
    its `product_group_id`); roots carry `null`.
    """

    id: str
    # Already localized: read-only dictionary, so copy/export match the screen.
    itemType: Literal["Группа", "Продукт"]
    # 0 = root, 1 = its child, and so on.
    level: int = 0
    code: str
    name: str
    parentId: str | None = None
    # «Опасный» belongs to the group: the shared nomenclature reader copies it
    # onto every product in that group, so the tree shows the same flag on both
    # levels. «ЕТСНГ» stays group-only (products carry an empty string).
    # NULL passes straight through — an unset corporate flag on a group AND on
    # its products renders as a genuinely empty cell (no unchecked checkbox),
    # exactly like the plan's nullable «Наличие МТР».
    isHazardous: bool | None = None
    tariffNomenclature: str = ""
    # Number of DIRECT children only (products + subgroups hanging off this
    # group); grandchildren are not counted. Computed on read from parentId,
    # never stored in `dict`. Products always carry 0.
    childCount: int = 0


class MappingsNomenclatureRowRead(NomenclatureRowRead):
    uom: str | None = None
    packaging: str | None = None
    packagingUom: str | None = None
    conversionCoeff: float | None = None
    packagingCount: float | None = None
    referenceQuantity: float | None = None
    referenceUom: str | None = None


class MappingsProductRowRead(DictServiceFields):
    """One `dict.products` product: its id, labels, group and allowed unit."""

    id: str
    code: str
    fullname: str
    productGroupId: str | None
    uomId: str | None


class MappingsAllowedUnitRead(BaseModel):
    productGroupId: str
    uomId: str


class MappingsUomRowRead(DictServiceFields):
    """One immutable `dict.uom` option (a hierarchical unit)."""

    id: str
    code: str = ""
    shortname: str
    fullname: str = ""
    # Corporate `dict.uom.parent_id`: null is an эталонная unit, every other
    # unit is производная. `itemType` is DERIVED here, not stored, so the grid
    # and the Excel export always show the same two values for that column.
    parentId: str | None = None
    itemType: Literal["Эталонная", "Производная"] = "Эталонная"
    # `dict.uom.conv_coeff` — nullable numeric(10,9) conversion factor.
    convCoeff: float | None = None
    # Number of DIRECT child units by parentId, computed on read (never stored).
    childCount: int = 0


class MappingsOrgRowRead(DictServiceFields):
    """One immutable `dict.orgs` option — the «Актив» is its `prefix_ru`."""

    id: str
    branch: str = ""
    shortname: str = ""
    fullname: str = ""
    inn: str = ""
    prefixRu: str
    prefixEn: str = ""
    entryDate: date | None = None
    exitDate: date | None = None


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


class ProductProducerMappingRowRead(BaseModel):
    """One product/seller/producer mapping with labels resolved from `dict`."""

    id: UUID
    productId: UUID
    productName: str
    resellerId: UUID
    resellerPrefixRu: str
    actualProducerId: UUID
    actualProducerPrefixRu: str
    periodStart: date
    periodEnd: date
    createdAt: datetime
    updatedAt: datetime
    updatedBy: str


class ProductProducerMappingCreateRequest(BaseModel):
    """Insert a complete product-producer mapping row."""

    productId: UUID
    resellerId: UUID
    actualProducerId: UUID
    periodStart: date
    periodEnd: date


class ProductProducerMappingCellUpdate(BaseModel):
    """One editable cell; the service validates the field/value pair."""

    field: str
    value: object


class ProductProducerMappingViewRead(BaseModel):
    """The whole product-producer mapping table (not period-scoped)."""

    rows: list[ProductProducerMappingRowRead]


class MappingsUserRowRead(BaseModel):
    """A project member. The project has only `admin` and `blocked` roles."""

    id: UUID
    email: str
    fullname: str
    role: ProjectRole
    createdAt: datetime
    updatedAt: datetime
    updatedBy: str
    # Same read-only audit column as every other project's users tab.
    lastAuthenticatedAt: datetime | None = None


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

    section: Literal[
        "mappingsRows",
        "mappingsProducers",
        "mappingsProductGroups",
        "mappingsUom",
        "mappingsOrgs",
        "mappingsUsers",
    ]
    headerPinned: bool = True
    columns: list[ExportColumnRequest] = Field(min_length=1, max_length=64)
    rowIds: list[str] | None = None
    fileName: str = Field(min_length=1, max_length=255)
    valuesOnly: bool = True
