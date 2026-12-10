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
            "productGroupId",
            "productGroupName",
            "uomId",
            "uomShortname",
            "orgId",
            "orgPrefixRu",
            "periodStart",
            "periodEnd",
            "createdAt",
            "updatedAt",
            "updatedBy",
        }
    ),
    MAPPINGS_SECTION_PRODUCT_GROUPS: frozenset(
        {
            "level",
            "itemType",
            "code",
            "name",
            "uom",
            "packaging",
            "packagingUom",
            "conversionCoeff",
            "packagingCount",
            "referenceQuantity",
            "referenceUom",
            "childCount",
            "createdAt",
            "updatedAt",
            "updatedBy",
        }
    ),
    MAPPINGS_SECTION_UOM: frozenset(
        {
            "itemType",
            "code",
            "shortname",
            "fullname",
            "convCoeff",
            "childCount",
            "createdAt",
            "updatedAt",
            "updatedBy",
        }
    ),
    MAPPINGS_SECTION_ORGS: frozenset(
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
    MAPPINGS_SECTION_PRODUCERS: frozenset(
        {
            "productId",
            "productName",
            "resellerId",
            "resellerPrefixRu",
            "actualProducerId",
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


# The grid sends the UUID column keys; the workbook must contain the labels
# the user sees, which the server resolves from `dict` into sibling DTO fields.
_DISPLAY_KEYS = {
    "productGroupId": "productGroupName",
    "uomId": "uomShortname",
    "orgId": "orgPrefixRu",
    "productId": "productName",
    "resellerId": "resellerPrefixRu",
    "actualProducerId": "actualProducerPrefixRu",
}


def render_workbook(request: MappingsExportViewRequest, rows: Sequence[BaseModel]) -> bytes:
    """Build the section workbook and return its bytes (no disk write)."""
    columns = [
        column.model_copy(update={"key": _DISPLAY_KEYS.get(column.key, column.key)}) for column in request.columns
    ]
    sink = BytesIO()
    writer = TableWorkbookWriter(
        sink,
        safe_sheet_name(SECTION_SHEET_NAMES[request.section]),
        columns,
        header_pinned=request.headerPinned,
        row_total=len(rows),
        values_only=request.valuesOnly,
    )
    writer.write_rows(rows)
    writer.close()
    return sink.getvalue()
