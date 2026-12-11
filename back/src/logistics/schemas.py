"""Read models of the «Логистика» dictionaries backed by the external `dict` schema."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

from src.auth.models import ProjectRole
from src.common.export import ExportColumnRequest  # noqa: TC001 — Pydantic needs the runtime model

from .models import LogisticsPriceKind  # noqa: TC001 — Pydantic needs the runtime enum


class LogisticsCountryRowRead(BaseModel):
    """One country: the corporate `dict.countries` card and its computed market."""

    id: str
    shortname: str
    fullname: str = ""
    alpha2: str = ""
    alpha3: str = ""
    sng: bool = False
    ts: bool = False
    brics: bool = False
    eu: bool = False
    # RU → РФ; ts or sng → БЗ; otherwise ДЗ. Computed by the reader, never stored.
    market: Literal["РФ", "БЗ", "ДЗ"]


class LogisticsTransportRowRead(BaseModel):
    """
    One transport type × vehicle type pair.

    The dictionary is rendered as a grouped table: the transport type cell is
    merged over its vehicle types. A type with no mapped vehicles still gets a
    single row with an empty ``vehicleType`` — the type itself must not vanish.
    """

    id: str
    transportTypeId: str
    transportType: str
    # The vehicle-type id (a source UUID); null for a type without mappings.
    vehicleTypeId: str | None
    vehicleType: str


class LogisticsRegionRowRead(BaseModel):
    """
    One federal district × RF subject pair from `dict.regions`/`dict.districts`.

    The first two columns are merged over consecutive subjects of one district;
    `districtId` is the stable grouping key the grid and the Excel export use.
    """

    id: str
    districtId: str = ""
    districtShortname: str = ""
    districtFullname: str = ""
    code: str
    shortname: str
    fullname: str = ""


class LogisticsRoutePointRowRead(BaseModel):
    """One `dict.routepoints` card with resolved reference labels."""

    id: str
    name: str
    code: str = ""
    routepointTypeName: str = ""
    countryId: UUID | None = None
    countryName: str = ""
    regionName: str = ""
    city: str = ""
    cityDistrict: str = ""
    settlement: str = ""
    station: str = ""
    port: str = ""
    street: str = ""
    building: str = ""
    address: str = ""


class LogisticsOrgRowRead(BaseModel):
    """One immutable `dict.orgs` row; the «Актив» label is its `prefix_ru`."""

    id: str
    branch: str = ""
    shortname: str = ""
    fullname: str = ""
    inn: str = ""
    prefixRu: str
    prefixEn: str = ""
    entryDate: date | None = None
    exitDate: date | None = None
    createdAt: datetime | None = None
    updatedAt: datetime | None = None
    updatedBy: str = ""


class LogisticsProductGroupRowRead(BaseModel):
    """One `dict.product_groups` option for the «Номенклатурная группа» cell."""

    id: str
    code: str
    name: str
    isHazardous: bool = False
    tariffNomenclature: str = ""


class LogisticsRatePeriodRead(BaseModel):
    """A month with a USD rate in the corporate source — a selectable period."""

    year: int
    month: int


class LogisticsUserRowRead(BaseModel):
    """One member of the «Логистика» project with its role and asset grants."""

    id: UUID
    email: str
    fullname: str
    # admin | reviewer | asset_worker | blocked. `isActive` is derived from it
    # (blocked → false) and stays for the shared access checks.
    role: ProjectRole
    isActive: bool
    assetIds: list[UUID]
    assetNames: list[str]
    lastAuthenticatedAt: datetime | None
    createdAt: datetime
    updatedAt: datetime
    updatedBy: str


class LogisticsUserCreateRequest(BaseModel):
    """Add a project member with a role (blocked by default) and its assets."""

    email: EmailStr
    fullname: str | None = Field(default=None, max_length=255)
    role: ProjectRole = ProjectRole.BLOCKED
    assetIds: list[UUID] = Field(default_factory=list)


class LogisticsUserUpdateRequest(BaseModel):
    """Edit the mutable fields of a membership; email is immutable."""

    fullname: str | None = None
    role: ProjectRole | None = None
    # The grid edits the assets by NAME (the generic multi-asset cell carries
    # names), the dialog sends ids; either is accepted.
    assetIds: list[UUID] | None = None
    assetNames: list[str] | None = None


# A rate/weight: non-negative, two decimal places, at most 18 digits.
RateDecimal = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]


class LogisticsRateRowRead(BaseModel):
    """One «Ставка» row with its computed columns."""

    id: UUID
    periodDate: date
    assetId: UUID
    assetName: str
    # Reference into `dict.product_groups`; the label carries the code in
    # brackets, as in the «Справочное значение» column of «Мэппинги».
    productGroupId: UUID | None
    productGroupName: str
    # Computed from the group: `is_hazardous` → «Опасный», `tariff_nomenclature` →
    # «ЕТСНГ». Neither is stored in `l_rates`.
    dangerous: bool
    etsng: str
    # Computed from the two countries: the destination market for a shipment
    # from Russia (РФ/БЗ/ДЗ), otherwise «Импорт»/«Экспорт».
    direction: Literal["РФ", "БЗ", "ДЗ", "Импорт", "Экспорт"] | None
    countryFromId: UUID | None = None
    countryFromName: str
    # A `dict.routepoints` reference; `originPoint`/`destinationPoint` are the
    # server-resolved «name (code)» labels, never stored in `l_rates`.
    originPointId: UUID | None
    originPoint: str | None
    countryToId: UUID | None = None
    countryToName: str
    destinationPointId: UUID | None
    destinationPoint: str | None
    transportTypeId: UUID
    transportTypeName: str
    vehicleTypeId: UUID | None
    vehicleTypeName: str
    loadingTons: float
    # Cost fields belong to the viewed period. NULL means no cost row exists
    # there yet — the grid shows empty cells, not zeros.
    freightRateRub: float | None = None
    # Persisted counterpart of the ruble rate: the server recomputes whichever
    # currency the client did NOT type from the one it did.
    freightRateUsd: float | None = None
    pprRateRub: float | None = None
    pprRateUsd: float | None = None
    deliveryRateRub: float | None = None
    deliveryRateUsd: float | None = None
    # «Ставка за 1 тонну» is derived: the sum of the three rub rates and the
    # sum of their dollar equivalents.
    netRateRub: float | None = None
    netRateUsd: float | None = None
    # The previous month's net rates for the SAME asset × route × transport —
    # the base of the month-over-month deviations (null: no previous row).
    prevNetRateRub: float | None
    prevNetRateUsd: float | None
    # Computed: net − the previous month's net. «%» is temporarily the rub
    # difference too (the division arrives with the real percentage formula).
    deviationRub: float | None
    deviationUsd: float | None
    deviationPercent: float | None
    priceKind: LogisticsPriceKind
    note: str | None
    createdAt: datetime
    updatedAt: datetime
    updatedBy: str


class LogisticsRateCreateRequest(BaseModel):
    """Create an immutable route and its optional initial costs."""

    periodDate: date
    # Omitted by an asset worker: the server stamps their own asset.
    assetId: UUID | None = None
    productGroupId: UUID | None = None
    originPointId: UUID | None = None
    destinationPointId: UUID | None = None
    transportTypeId: UUID
    vehicleTypeId: UUID | None = None
    loadingTons: RateDecimal
    priceKind: LogisticsPriceKind
    freightRateRub: RateDecimal | None = None
    freightRateUsd: RateDecimal | None = None
    pprRateRub: RateDecimal | None = None
    pprRateUsd: RateDecimal | None = None
    deliveryRateRub: RateDecimal | None = None
    deliveryRateUsd: RateDecimal | None = None
    note: str | None = None


class LogisticsRateCellUpdate(BaseModel):
    """One cost cell of a route; without `periodDate` the route's own period is used."""

    periodDate: date | None = None
    field: str
    value: object


class LogisticsRateBatchCell(BaseModel):
    rowId: UUID
    field: str
    value: object


class LogisticsRateBatchUpdate(BaseModel):
    periodDate: date
    updates: list[LogisticsRateBatchCell] = Field(min_length=1)


class LogisticsRateReportPeriodRead(BaseModel):
    periodDate: date
    rows: list[LogisticsRateRowRead]


class LogisticsRateReportRead(BaseModel):
    periods: list[LogisticsRateReportPeriodRead]


class LogisticsRateViewRead(BaseModel):
    """The period view: its rows plus the FX rate used for the dollar columns."""

    periodDate: date
    usdRate: float
    rows: list[LogisticsRateRowRead]


class LogisticsExportViewRequest(BaseModel):
    """Excel export of a «Логистика» grid («вся» / «видимая»)."""

    section: Literal[
        "logisticsRates",
        "logisticsProductGroups",
        "logisticsCountries",
        "logisticsRegions",
        "logisticsRoutePoints",
        "logisticsTransportTypes",
        "logisticsOrgs",
        "logisticsUsers",
    ]
    headerPinned: bool = True
    columns: list[ExportColumnRequest] = Field(min_length=1, max_length=64)
    # Rates rows are UUIDs, the dictionary rows are string ids (including the
    # built-in fallback ids) — the export accepts either as text.
    rowIds: list[str] | None = None
    fileName: str = Field(min_length=1, max_length=255)
    # «Ставки» are period-scoped: the grid shows one month/year.
    month: int | None = Field(default=None, ge=1, le=12)
    year: int | None = Field(default=None, ge=2000, le=2100)
    start: date | None = None
    end: date | None = None
    # Formula mode writes live deviation formulas with the previous net rate as
    # a constant operand; the default writes stored values.
    valuesOnly: bool = True


class LogisticsDictionaryRead[T](BaseModel):
    """
    A dictionary payload plus where it came from.

    ``external`` — rows read from the corporate ``dict`` schema;
    ``fallback`` — the table is absent and the grid shows the built-in demo
    values (the UI warns about it).
    """

    source: Literal["external", "fallback"]
    rows: list[T]
