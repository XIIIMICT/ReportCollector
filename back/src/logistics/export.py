"""
Excel export of the «Логистика» grids.

Every tab (the main «Ставки» table, the read-only dictionaries and the project
users) exports through the shared streaming renderer
(`src.common.xlsx_table`): the client sends its column shape («вся» — without
rowIds, «видимая» — with), the server re-validates the keys against the
section allowlist and writes the rows. The «Ставки» rows are scoped exactly like
the grid: an asset worker exports only their own assets' rows.
"""

from collections.abc import Sequence
from io import BytesIO
from typing import TYPE_CHECKING

from openpyxl.utils import get_column_letter

from src.common.export import (
    ExportColumnLike,
    ExportValidationError,
    safe_sheet_name,
    validate_columns_allowed,
    validate_export_shape,
)
from src.common.xlsx_table import TableWorkbookWriter

if TYPE_CHECKING:
    from pydantic import BaseModel

    from .schemas import LogisticsExportViewRequest

SECTION_SHEET_NAMES: dict[str, str] = {
    "logisticsRates": "Ставки",
    "logisticsProductGroups": "Номенклатура",
    "logisticsCountries": "Страны",
    "logisticsRegions": "Субъекты РФ",
    "logisticsRoutePoints": "Пункты отправки/доставки",
    "logisticsTransportTypes": "Типы транспорта и подвижного состава",
    "logisticsOrgs": "Активы",
    "logisticsUsers": "Пользователи",
}

# Keep in sync with the grid descriptors of the «Логистика» sections.
ALLOWED_KEYS: dict[str, frozenset[str]] = {
    "logisticsRates": frozenset(
        {
            "assetId",
            "assetName",
            "productGroupId",
            "productGroupName",
            "dangerous",
            "etsng",
            "direction",
            "countryFromId",
            "countryFromName",
            "originPointId",
            "originPoint",
            "countryToId",
            "countryToName",
            "destinationPointId",
            "destinationPoint",
            "transportTypeId",
            "transportTypeName",
            "vehicleTypeId",
            "vehicleTypeName",
            "loadingTons",
            "freightRateRub",
            "freightRateUsd",
            "pprRateRub",
            "pprRateUsd",
            "deliveryRateRub",
            "deliveryRateUsd",
            "netRateRub",
            "netRateUsd",
            "priceKind",
            "note",
            # The deviation columns are computed from the previous month's net
            # rates; they are part of the grid, so the export accepts them.
            "deviationRub",
            "deviationUsd",
            "deviationPercent",
            "createdAt",
            "updatedAt",
            "updatedBy",
        }
    ),
    "logisticsProductGroups": frozenset(
        {"level", "itemType", "code", "name", "isHazardous", "tariffNomenclature", "childCount"}
    ),
    "logisticsCountries": frozenset(
        {
            "shortname",
            "fullname",
            "alpha2",
            "alpha3",
            "sng",
            "ts",
            "brics",
            "eu",
            "market",
            "createdAt",
            "updatedAt",
            "updatedBy",
        }
    ),
    "logisticsRegions": frozenset(
        {
            "districtShortname",
            "districtFullname",
            "code",
            "shortname",
            "fullname",
        }
    ),
    "logisticsRoutePoints": frozenset(
        {
            "name",
            "code",
            "routepointTypeName",
            "countryName",
            "regionName",
            "city",
            "cityDistrict",
            "settlement",
            "station",
            "port",
            "street",
            "building",
            "address",
        }
    ),
    "logisticsTransportTypes": frozenset({"transportType", "vehicleType", "createdAt", "updatedAt", "updatedBy"}),
    "logisticsOrgs": frozenset(
        {
            "branch",
            "shortname",
            "fullname",
            "inn",
            "prefixRu",
            "prefixEn",
            "entryDate",
            "exitDate",
            "createdAt",
            "updatedAt",
            "updatedBy",
        }
    ),
    "logisticsUsers": frozenset(
        {
            "email",
            "fullname",
            "role",
            "assetNames",
            "lastAuthenticatedAt",
            "createdAt",
            "updatedAt",
            "updatedBy",
        }
    ),
}


# The grid merges the grouping column over its run: «Страны» group by market,
# «Тип транспорта» by the transport type, «Субъекты РФ» merge BOTH district columns
# over consecutive subjects (CellMergePlugin). The export mirrors it — only
# when those columns are actually exported.
DATA_MERGE_KEYS: dict[str, tuple[str, ...]] = {
    "logisticsCountries": ("market",),
    "logisticsRegions": ("districtShortname", "districtFullname"),
    "logisticsTransportTypes": ("transportType",),
}


def merge_rows_by(section: str, columns: Sequence[ExportColumnLike]) -> tuple[str, ...]:
    """Return the exported grouping columns whose runs the sheet merges."""
    exported = {column.key for column in columns}
    return tuple(key for key in DATA_MERGE_KEYS.get(section, ()) if key in exported)


def validate_request(request: LogisticsExportViewRequest) -> None:
    """Validate the shared shape, the section allowlist and the rates period."""
    validate_export_shape(request)
    allowed = ALLOWED_KEYS.get(request.section)
    if allowed is None:
        message = "Неизвестный раздел «Логистики» для выгрузки."
        raise ExportValidationError(message)
    if request.start is not None or request.end is not None:
        if (
            request.section != "logisticsRates"
            or request.start is None
            or request.end is None
            or request.start.day != 1
            or request.end.day != 1
            or request.start > request.end
            or request.start.year < 2000
            or request.end.year > 2100
            or request.month is not None
            or request.year is not None
        ):
            message = "Некорректный период отчёта."
            raise ExportValidationError(message)
        fields = (
            "freightRateRub",
            "freightRateUsd",
            "pprRateRub",
            "pprRateUsd",
            "deliveryRateRub",
            "deliveryRateUsd",
            "netRateRub",
            "netRateUsd",
        )
        current = request.start
        dynamic = set()
        while current is not None and current <= request.end:
            dynamic.update(f"report_{current.year:04d}_{current.month:02d}_{field}" for field in fields)
            if current == request.end:
                break
            current = current.replace(year=current.year + (current.month == 12), month=current.month % 12 + 1)
        allowed = allowed | dynamic
    elif request.section == "logisticsRates" and (request.month is None or request.year is None):
        message = "Для выгрузки ставок выберите месяц и год."
        raise ExportValidationError(message)
    validate_columns_allowed(request.columns, allowed)


def _deviation_formulas(request: LogisticsExportViewRequest) -> dict[str, str]:
    """
    Live deviation formulas for the rates sheet (formula mode only).

    The previous month's net is not a column in the grid, so it is embedded as
    a constant from the same exported row. The amount deviations reconstruct it
    as ``net - deviation``; the percentage uses the previous ruble net directly.
    When the net column is not exported the stored value is kept.
    """
    if request.valuesOnly or request.section != "logisticsRates":
        return {}
    formulas: dict[str, str] = {}
    for key, net_key in (
        ("deviationRub", "netRateRub"),
        ("deviationUsd", "netRateUsd"),
        ("deviationPercent", "netRateRub"),
    ):
        index = next((i for i, column in enumerate(request.columns) if column.key == net_key), None)
        if index is None:
            continue
        cell = f"{get_column_letter(index + 1)}{{row}}"
        if key == "deviationPercent":
            formulas[key] = f'IF({{prevNetRateRub}}=0,"",({cell}-{{prevNetRateRub}})/{{prevNetRateRub}}*100)'
        else:
            formulas[key] = f"{cell}-({{{net_key}}}-{{{key}}})"
    return formulas


# The grid sends the UUID keys of its select columns; the workbook shows the
# human-readable labels already present in the row DTO (a soft-deleted label
# carries the «УДАЛЕНО: » prefix).
_RATES_DISPLAY_KEYS = {
    "assetId": "assetName",
    "countryFromId": "countryFromName",
    "countryToId": "countryToName",
    "transportTypeId": "transportTypeName",
    "vehicleTypeId": "vehicleTypeName",
}


class _DisplayKeyRow:
    """Expose a row's select keys as their display values to the workbook writer."""

    def __init__(self, row: BaseModel) -> None:
        self._values = row.model_dump()

    def model_dump(self) -> dict[str, object]:
        values = dict(self._values)
        if values.get("prevNetRateRub") is None:
            values["prevNetRateRub"] = 0
        for key, display in _RATES_DISPLAY_KEYS.items():
            if key in values and display in values:
                values[key] = values[display]
        return values


def render_workbook(request: LogisticsExportViewRequest, rows: Sequence[BaseModel]) -> bytes:
    """Build the section workbook and return its bytes (no disk write)."""
    export_rows: Sequence[BaseModel | _DisplayKeyRow] = (
        [_DisplayKeyRow(row) for row in rows] if request.section == "logisticsRates" else rows
    )
    sink = BytesIO()
    writer = TableWorkbookWriter(
        sink,
        safe_sheet_name(SECTION_SHEET_NAMES[request.section]),
        request.columns,
        header_pinned=request.headerPinned,
        row_total=len(rows),
        merge_rows_by=merge_rows_by(request.section, request.columns),
        calculated=_deviation_formulas(request),
        values_only=request.valuesOnly,
    )
    writer.write_rows(export_rows)
    writer.close()
    return sink.getvalue()
