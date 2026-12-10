"""Read and write models of «Мэппинги групп продукции»."""

from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any, NoReturn
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.collab.locking import project_write

if TYPE_CHECKING:
    from src.auth.models import User

from .constants import MAPPINGS_PROJECT_KEY, MAPPINGS_ROW_FIELDS, MAPPINGS_SOURCE_SCHEMA
from .dictionaries import _qualified, deleted_label, read_allowed_units
from .errors import MappingsNotFoundError, MappingsSourceUnavailableError, MappingsValidationError
from .models import ProductGroupMapping
from .schemas import ProductGroupMappingCreateRequest, ProductGroupMappingRowRead

# The wire field names map 1:1 to the stored snake_case columns. Keeping the
# map explicit prevents an arbitrary PATCH field from reaching SQLAlchemy.
_FIELD_TO_ATTR = {
    "userValue": "user_value",
    "productId": "product_id",
    "uomId": "uom_id",
    "orgId": "org_id",
    "periodStart": "period_start",
    "periodEnd": "period_end",
}
_REFERENCE_FIELDS = {
    "productId": ("product_id", "products", "Продукт"),
    "uomId": ("uom_id", "uom", "Единица измерения"),
    "orgId": ("org_id", "orgs", "Актив"),
}

LabelMap = dict[UUID, tuple[str, bool]]


def _invalid(message: str) -> NoReturn:
    raise MappingsValidationError(message)


def _missing(message: str) -> NoReturn:
    raise MappingsNotFoundError(message)


async def _require_external_tables(session: AsyncSession) -> None:
    """Fail with a readable message when a referenced `dict` table is absent."""
    tables = ("products", "uom", "orgs")
    checks = " OR ".join(f"to_regclass(:t{index}) IS NULL" for index in range(len(tables)))
    statement = text(f"SELECT {checks}").bindparams(
        **{f"t{index}": f"{MAPPINGS_SOURCE_SCHEMA}.{table}" for index, table in enumerate(tables)}
    )
    missing = (await session.exec(statement)).scalars().one()  # ty: ignore[no-matching-overload]
    if missing:
        message = (
            "Справочники «Мэппингов» недоступны: в схеме "
            f"{MAPPINGS_SOURCE_SCHEMA} нет нужных таблиц. Загрузите справочники dict "
            "или укажите MAPPINGS_DICT_SCHEMA."
        )
        raise MappingsSourceUnavailableError(message)


async def _label_map(session: AsyncSession, table: str, label_column: str, ids: list[UUID] | None = None) -> LabelMap:
    """One external dictionary as `{id: (label, soft_deleted)}`."""
    scope = " WHERE id = ANY(CAST(:ids AS uuid[]))" if ids is not None else ""
    rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            text(
                f"SELECT id, {label_column}, {'code, ' if table == 'products' else ''}deleted_at FROM {_qualified(MAPPINGS_SOURCE_SCHEMA, table)}{scope}"  # noqa: S608 — identifier is whitelisted
            ),
            params={"ids": ids} if ids is not None else None,
        )
    ).all()
    return {
        UUID(str(row.id)): (
            (f"{row.fullname} ({row.code})" if table == "products" else str(getattr(row, label_column))),
            row.deleted_at is not None,
        )
        for row in rows
    }


async def _external_maps(
    session: AsyncSession,
    *,
    product_ids: list[UUID] | None = None,
    uom_ids: list[UUID] | None = None,
    org_ids: list[UUID] | None = None,
) -> tuple[LabelMap, LabelMap, LabelMap]:
    """Read all three dictionaries once per page or validation."""
    await _require_external_tables(session)
    return (
        await _label_map(session, "products", "fullname", product_ids),
        await _label_map(session, "uom", "shortname", uom_ids),
        await _label_map(session, "orgs", "prefix_ru", org_ids),
    )


def _mapping_row_read(
    row: ProductGroupMapping,
    products: LabelMap,
    uoms: LabelMap,
    orgs: LabelMap,
) -> ProductGroupMappingRowRead:
    product = products.get(row.product_id)
    uom = uoms.get(row.uom_id) if row.uom_id is not None else None
    org = orgs.get(row.org_id)
    return ProductGroupMappingRowRead(
        id=row.id,
        userValue=row.user_value,
        productId=row.product_id,
        productName=deleted_label(*product) if product is not None else "",
        uomId=row.uom_id,
        uomShortname=deleted_label(*uom) if uom is not None else "",
        orgId=row.org_id,
        orgPrefixRu=deleted_label(*org) if org is not None else "",
        periodStart=row.period_start,
        periodEnd=row.period_end,
        createdAt=row.created_at,
        updatedAt=row.updated_at,
        updatedBy=getattr(row, "updated_by", "") or "",
    )


def mapping_snapshot(row: ProductGroupMapping) -> dict[str, Any]:
    """Serializable row state for the create/delete journal actions."""
    return {
        "id": str(row.id),
        "userValue": row.user_value,
        "productId": str(row.product_id),
        "uomId": str(row.uom_id) if row.uom_id is not None else None,
        "orgId": str(row.org_id),
        "periodStart": row.period_start.isoformat(),
        "periodEnd": row.period_end.isoformat(),
    }


async def read_mapping_rows(session: AsyncSession) -> list[ProductGroupMappingRowRead]:
    """Return the whole table in a stable order with labels from `dict`."""
    products, uoms, orgs = await _external_maps(session)
    rows = (
        await session.exec(
            select(ProductGroupMapping).order_by(
                col(ProductGroupMapping.user_value),
                col(ProductGroupMapping.period_start),
                col(ProductGroupMapping.id),
            )
        )
    ).all()
    return [_mapping_row_read(row, products, uoms, orgs) for row in rows]


async def read_mapping_row(session: AsyncSession, row_id: UUID) -> ProductGroupMappingRowRead:
    """Return one row with its resolved labels."""
    row = await session.get(ProductGroupMapping, row_id)
    if row is None:
        _missing("Строка мэппинга не найдена.")
    products, uoms, orgs = await _external_maps(
        session,
        product_ids=[row.product_id],
        uom_ids=[row.uom_id] if row.uom_id else [],
        org_ids=[row.org_id],
    )
    return _mapping_row_read(row, products, uoms, orgs)


def _parse_reference_id(value: object, field: str) -> UUID:
    try:
        parsed = UUID(str(value))
    except ValueError, TypeError, AttributeError:
        _invalid(f"Некорректное значение поля «{field}».")
    return parsed


async def _reference_id(value: object, labels: LabelMap, field: str) -> UUID:
    parsed = _parse_reference_id(value, field)
    found = labels.get(parsed)
    if found is None or found[1]:
        _invalid(f"Выбранное значение поля «{field}» отсутствует в справочнике.")
    return parsed


def _date(value: object, field: str) -> date:
    """Parse an ISO date; the grid always sends `YYYY-MM-DD`."""
    if not isinstance(value, str):
        _invalid(f"Некорректная дата поля «{field}».")
    try:
        return date.fromisoformat(value)
    except ValueError:
        _invalid(f"Некорректная дата поля «{field}».")


def _check_period(start: date, end: date) -> None:
    if end <= start:
        _invalid("Конец периода должен быть позже начала периода.")


async def _check_no_overlap(
    session: AsyncSession,
    *,
    user_value: str,
    org_id: UUID,
    start: date,
    end: date,
    exclude_id: UUID | None = None,
) -> None:
    """
    Reject a period that overlaps another one for the SAME business key.

    «Касание границ» is forbidden too, hence the inclusive comparisons. The row
    being edited is excluded by its stable `id`.
    """
    query = select(col(ProductGroupMapping.id)).where(
        col(ProductGroupMapping.user_value) == user_value,
        col(ProductGroupMapping.org_id) == org_id,
        col(ProductGroupMapping.period_start) <= end,
        col(ProductGroupMapping.period_end) >= start,
    )
    if exclude_id is not None:
        query = query.where(col(ProductGroupMapping.id) != exclude_id)
    if (await session.exec(query.limit(1))).first() is not None:
        _invalid("Период пересекается или касается другого периода для этого значения и актива.")


def _same_id(left: object, right: object) -> bool:
    """Compare reference ids as strings: corporate dict ids need not be UUIDs."""
    return str(left).strip().lower() == str(right).strip().lower()


async def _allowed_uom_ids(session: AsyncSession, product_id: UUID) -> set[str] | None:
    """
    Return unit ids selectable for a product; `None` means "no matrix to enforce".

    A stand without `dict.products` gets demo pairs with synthetic ids
    (`fallback-product-group:*`), so there is nothing real to validate against.
    """
    payload = await read_allowed_units(session, product_id)
    if payload.source == "fallback":
        return None
    return {pair.uomId for pair in payload.rows}


async def _check_product_pair(session: AsyncSession, product_id: UUID, uom_id: UUID | None) -> None:
    """Only units linked to this product or its packaging are selectable."""
    if uom_id is None:
        return
    allowed = await _allowed_uom_ids(session, product_id)
    if allowed is None:
        return
    if not any(_same_id(item, uom_id) for item in allowed):
        _invalid("Для выбранного продукта недоступна эта единица измерения.")


@project_write(MAPPINGS_PROJECT_KEY, exclusive=True)
async def create_mapping(
    session: AsyncSession,
    *,
    request: ProductGroupMappingCreateRequest,
    editor: User,
) -> tuple[ProductGroupMapping, ProductGroupMappingRowRead]:
    """Insert a complete row after validating all references and the period."""
    products, uoms, orgs = await _external_maps(
        session,
        product_ids=[request.productId],
        uom_ids=[request.uomId] if request.uomId else [],
        org_ids=[request.orgId],
    )
    _check_period(request.periodStart, request.periodEnd)
    user_value = request.userValue.strip()
    if not user_value:
        _invalid("Заполните пользовательское значение.")
    product_id = await _reference_id(request.productId, products, "Продукт")
    uom_id = await _reference_id(request.uomId, uoms, "Единица измерения") if request.uomId is not None else None
    await _check_product_pair(session, product_id, uom_id)
    org_id = await _reference_id(request.orgId, orgs, "Актив")
    await _check_no_overlap(
        session,
        user_value=user_value,
        org_id=org_id,
        start=request.periodStart,
        end=request.periodEnd,
    )
    row = ProductGroupMapping(
        id=uuid4(),
        user_value=user_value,
        product_id=product_id,
        uom_id=uom_id,
        org_id=org_id,
        period_start=request.periodStart,
        period_end=request.periodEnd,
        updater_user_id=editor.id,
    )
    session.add(row)
    await session.flush()
    return row, _mapping_row_read(row, products, uoms, orgs)


@project_write(MAPPINGS_PROJECT_KEY, exclusive=False)
async def delete_mapping(session: AsyncSession, *, row_id: UUID) -> dict[str, Any]:
    """Delete one row; the caller journals its snapshot as an existence action."""
    row = await session.get(ProductGroupMapping, row_id)
    if row is None:
        _missing("Строка мэппинга не найдена.")
    snapshot = mapping_snapshot(row)
    await session.delete(row)
    await session.flush()
    return snapshot


async def _apply_value(
    session: AsyncSession,
    *,
    row: ProductGroupMapping,
    field: str,
    value: object,
    editor: User,
) -> tuple[object, object]:
    """Apply one cell; returns the journal's old/new wire values."""
    if field not in MAPPINGS_ROW_FIELDS:
        _invalid(f"Поле «{field}» недоступно для редактирования.")
    await _require_external_tables(session)
    attr = _FIELD_TO_ATTR[field]

    if field == "userValue":
        if not isinstance(value, str) or not value.strip():
            _invalid("Заполните пользовательское значение.")
        parsed: object = value.strip()
        old: object = row.user_value
    elif field == "uomId":
        # The unit is optional; an empty pick clears it.
        if value is None or (isinstance(value, str) and not value.strip()):
            parsed = None
        else:
            label = "Единица измерения"
            unit_id = _parse_reference_id(value, label)
            parsed = await _reference_id(unit_id, await _label_map(session, "uom", "shortname", [unit_id]), label)
        old = str(row.uom_id) if row.uom_id is not None else ""
    elif field in _REFERENCE_FIELDS:
        target_attr, table, label = _REFERENCE_FIELDS[field]
        ref_id = _parse_reference_id(value, label)
        candidates = (
            await _label_map(session, "products", "fullname", [ref_id])
            if table == "products"
            else await _label_map(session, "orgs", "prefix_ru", [ref_id])
        )
        parsed = await _reference_id(ref_id, candidates, label)
        old = str(getattr(row, target_attr))
    else:
        parsed = _date(value, field)
        old = getattr(row, attr).isoformat()

    start = parsed if field == "periodStart" else row.period_start
    end = parsed if field == "periodEnd" else row.period_end
    _check_period(start, end)  # ty: ignore[invalid-argument-type]
    candidate_value = parsed if field == "userValue" else row.user_value
    candidate_product = parsed if field == "productId" else row.product_id
    candidate_org = parsed if field == "orgId" else row.org_id
    if field == "productId":
        # A product with no units (or one incompatible with the current unit)
        # clears the unit instead of blocking the edit.
        allowed = await _allowed_uom_ids(session, candidate_product)  # ty: ignore[invalid-argument-type]
        if allowed is not None and (row.uom_id is None or not any(_same_id(item, row.uom_id) for item in allowed)):
            row.uom_id = None
    elif field == "uomId":
        await _check_product_pair(
            session,
            candidate_product,  # ty: ignore[invalid-argument-type]
            parsed,  # ty: ignore[invalid-argument-type]
        )
    await _check_no_overlap(
        session,
        user_value=str(candidate_value),
        org_id=candidate_org,  # ty: ignore[invalid-argument-type]
        start=start,  # ty: ignore[invalid-argument-type]
        end=end,  # ty: ignore[invalid-argument-type]
        exclude_id=row.id,
    )

    setattr(row, attr, parsed)
    row.updater_user_id = editor.id
    row.updated_at = datetime.now(UTC)
    session.add(row)
    await session.flush()
    new = "" if parsed is None else (parsed.isoformat() if isinstance(parsed, date) else str(parsed))
    return old, new


@project_write(MAPPINGS_PROJECT_KEY, exclusive=True)
async def update_mapping_cell(
    session: AsyncSession,
    *,
    row_id: UUID,
    field: str,
    value: object,
    editor: User,
) -> tuple[object, object]:
    """Validate and apply one editable cell."""
    row = await session.get(ProductGroupMapping, row_id)
    if row is None:
        _missing("Строка мэппинга не найдена.")
    return await _apply_value(session, row=row, field=field, value=value, editor=editor)


async def apply_mapping_value(
    session: AsyncSession,
    *,
    row_id: UUID,
    field: str,
    value: object,
    editor: User,
) -> None:
    """Replay a create/edit/delete for the shared undo/redo stack."""
    if field == "__created":
        if value is None:
            row = await session.get(ProductGroupMapping, row_id)
            if row is not None:
                await session.delete(row)
                await session.flush()
            return
        if not isinstance(value, dict):
            _invalid("Некорректное действие над строкой мэппинга.")
        await _check_no_overlap(
            session,
            user_value=str(value["userValue"]),
            org_id=UUID(str(value["orgId"])),
            start=date.fromisoformat(str(value["periodStart"])),
            end=date.fromisoformat(str(value["periodEnd"])),
            exclude_id=row_id,
        )
        session.add(
            ProductGroupMapping(
                id=row_id,
                user_value=str(value["userValue"]),
                product_id=UUID(str(value["productId"])),
                uom_id=(UUID(str(value["uomId"])) if value.get("uomId") else None),
                org_id=UUID(str(value["orgId"])),
                period_start=date.fromisoformat(str(value["periodStart"])),
                period_end=date.fromisoformat(str(value["periodEnd"])),
                updater_user_id=editor.id,
            )
        )
        await session.flush()
        return
    row = await session.get(ProductGroupMapping, row_id)
    if row is None:
        _missing("Строка мэппинга не найдена.")
    await _apply_value(session, row=row, field=field, value=value, editor=editor)
