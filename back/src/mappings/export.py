"""Excel export of the «Мэппинги» grids (the shared streaming workbook writer)."""

from collections.abc import Sequence
from io import BytesIO
from typing import TYPE_CHECKING

from src.common.export import (
    ExportValidationError,
    safe_sheet_name,
    validate_columns_allowed,
    validate_export_shape,
)
from src.common.xlsx_table import TableWorkbookWriter

from .constants import (
    MAPPINGS_SECTION_ORGS,
    MAPPINGS_SECTION_PRODUCERS,
    MAPPINGS_SECTION_PRODUCT_GROUPS,
    MAPPINGS_SECTION_ROWS,
    MAPPINGS_SECTION_UOM,
    MAPPINGS_SECTION_USERS,
)

if TYPE_CHECKING:
    from pydantic import BaseModel

    from .schemas import MappingsExportViewRequest


SECTION_SHEET_NAMES: dict[str, str] = {
    MAPPINGS_SECTION_ROWS: "Мэппинги групп продукции",
    MAPPINGS_SECTION_PRODUCERS: "Мэппинги продуктов и производителей",
    MAPPINGS_SECTION_PRODUCT_GROUPS: "Номенклатура",
    MAPPINGS_SECTION_UOM: "Единицы измерения",
    MAPPINGS_SECTION_ORGS: "Организации",
    MAPPINGS_SECTION_USERS: "Пользователи",
}

ALLOWED_KEYS: dict[str, frozenset[str]] = {
    MAPPINGS_SECTION_ROWS: frozenset(
        {
            "userValue",
            "productGroupName",
            "uomShortname",
            "orgShortname",
            "periodStart",
            "periodEnd",
            "createdAt",
            "updatedAt",
            "updatedBy",
        }
    ),
    MAPPINGS_SECTION_PRODUCT_GROUPS: frozenset({"itemType", "code", "name", "uom"}),
    MAPPINGS_SECTION_UOM: frozenset({"shortname"}),
    MAPPINGS_SECTION_ORGS: frozenset({"prefixRu"}),
    MAPPINGS_SECTION_PRODUCERS: frozenset(
        {
            "productName",
            "resellerPrefixRu",
            "actualProducerPrefixRu",
            "periodStart",
            "periodEnd",
            "createdAt",
            "updatedAt",
            "updatedBy",
        }
    ),
    MAPPINGS_SECTION_USERS: frozenset({"email", "fullname", "role", "lastAuthenticatedAt"}),
}


def validate_request(request: MappingsExportViewRequest) -> None:
    """Validate the shared export shape and the per-section column allowlist."""
    validate_export_shape(request)
    allowed = ALLOWED_KEYS.get(request.section)
    if allowed is None:
        message = "Неизвестный раздел «Мэппингов» для выгрузки."
        raise ExportValidationError(message)
    validate_columns_allowed(request.columns, allowed)


def render_workbook(request: MappingsExportViewRequest, rows: Sequence[BaseModel]) -> bytes:
    """Build the section workbook and return its bytes (no disk write)."""
    sink = BytesIO()
    writer = TableWorkbookWriter(
        sink,
        safe_sheet_name(SECTION_SHEET_NAMES[request.section]),
        request.columns,
        header_pinned=request.headerPinned,
        row_total=len(rows),
        values_only=request.valuesOnly,
    )
    writer.write_rows(rows)
    writer.close()
    return sink.getvalue()
