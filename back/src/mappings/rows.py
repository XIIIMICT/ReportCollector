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
from .dictionaries import _qualified, deleted_label, product_group_labels, read_products
from .errors import MappingsNotFoundError, MappingsSourceUnavailableError, MappingsValidationError
from .models import ProductGroupMapping
from .schemas import ProductGroupMappingCreateRequest, ProductGroupMappingRowRead

# The wire field names map 1:1 to the stored snake_case columns. Keeping the
# map explicit prevents an arbitrary PATCH field from reaching SQLAlchemy.
_FIELD_TO_ATTR = {
    "userValue": "user_value",
    "productGroupId": "product_group_id",
    "uomId": "uom_id",
    "orgId": "org_id",
    "periodStart": "period_start",
    "periodEnd": "period_end",
}
_REFERENCE_FIELDS = {
    "productGroupId": ("product_group_id", "product_groups", "Группа продукции"),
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
    tables = ("product_groups", "uom", "orgs")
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


async def _label_map(session: AsyncSession, table: str, label_column: str) -> LabelMap:
    """One external dictionary as `{id: (label, soft_deleted)}`."""
    rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            text(
                f"SELECT id, {label_column}, deleted_at FROM {_qualified(MAPPINGS_SOURCE_SCHEMA, table)}"  # noqa: S608 — identifier is whitelisted
            )
        )
    ).all()
    return {UUID(str(row.id)): (str(getattr(row, label_column)), row.deleted_at is not None) for row in rows}


async def _external_maps(session: AsyncSession) -> tuple[LabelMap, LabelMap, LabelMap]:
    """Read all three dictionaries once per page or validation."""
    await _require_external_tables(session)
    return (
        await product_group_labels(session),
        await _label_map(session, "uom", "shortname"),
        await _label_map(session, "orgs", "prefix_ru"),
    )


def _mapping_row_read(
    row: ProductGroupMapping,
    groups: LabelMap,
    uoms: LabelMap,
    orgs: LabelMap,
) -> ProductGroupMappingRowRead:
    group = groups.get(row.product_group_id)
    uom = uoms.get(row.uom_id) if row.uom_id is not None else None
    org = orgs.get(row.org_id)
    return ProductGroupMappingRowRead(
        id=row.id,
        userValue=row.user_value,
        productGroupId=row.product_group_id,
        productGroupName=deleted_label(*group) if group is not None else "",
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
        "productGroupId": str(row.product_group_id),
        "uomId": str(row.uom_id) if row.uom_id is not None else None,
        "orgId": str(row.org_id),
        "periodStart": row.period_start.isoformat(),
        "periodEnd": row.period_end.isoformat(),
    }


async def read_mapping_rows(session: AsyncSession) -> list[ProductGroupMappingRowRead]:
    """Return the whole table in a stable order with labels from `dict`."""
    groups, uoms, orgs = await _external_maps(session)
    rows = (
        await session.exec(
            select(ProductGroupMapping).order_by(
                col(ProductGroupMapping.user_value),
                col(ProductGroupMapping.period_start),
                col(ProductGroupMapping.id),
            )
        )
    ).all()
    return [_mapping_row_read(row, groups, uoms, orgs) for row in rows]


async def read_mapping_row(session: AsyncSession, row_id: UUID) -> ProductGroupMappingRowRead:
    """Return one row with its resolved labels."""
    groups, uoms, orgs = await _external_maps(session)
    row = await session.get(ProductGroupMapping, row_id)
    if row is None:
        _missing("Строка мэппинга не найдена.")
    return _mapping_row_read(row, groups, uoms, orgs)


async def _reference_id(value: object, labels: LabelMap, field: str) -> UUID:
    """Accept only an active, existing dictionary row."""
    try:
        parsed = UUID(str(value))
    except ValueError, TypeError, AttributeError:
        _invalid(f"Некорректное значение поля «{field}».")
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
        _invalid("Период пересекается или касается другого периода для этого значения и группы продукции.")


def _same_id(left: object, right: object) -> bool:
    """Compare reference ids as strings: corporate dict ids need not be UUIDs."""
    return str(left).strip().lower() == str(right).strip().lower()


async def _allowed_uom_ids(session: AsyncSession, group_id: UUID) -> set[str] | None:
    """
    Return unit ids selectable for a group; `None` means "no matrix to enforce".

    A stand without `dict.products` gets demo pairs with synthetic ids
    (`fallback-product-group:*`), so there is nothing real to validate against.
    """
    payload = await read_products(session)
    if payload.source == "fallback":
        return None
    return {pair.uomId for pair in payload.rows if _same_id(pair.productGroupId, group_id)}


async def _check_product_pair(session: AsyncSession, group_id: UUID, uom_id: UUID | None) -> None:
    """Only units listed for this group in `dict.products` are selectable."""
    if uom_id is None:
        return
    allowed = await _allowed_uom_ids(session, group_id)
    if allowed is None:
        return
    if not any(_same_id(item, uom_id) for item in allowed):
        _invalid("Для выбранной группы продукции недоступна эта единица измерения.")


@project_write(MAPPINGS_PROJECT_KEY, exclusive=True)
async def create_mapping(
    session: AsyncSession,
    *,
    request: ProductGroupMappingCreateRequest,
    editor: User,
) -> ProductGroupMapping:
    """Insert a complete row after validating all references and the period."""
    groups, uoms, orgs = await _external_maps(session)
    _check_period(request.periodStart, request.periodEnd)
    user_value = request.userValue.strip()
    if not user_value:
        _invalid("Заполните пользовательское значение.")
    group_id = await _reference_id(request.productGroupId, groups, "Группа продукции")
    uom_id = await _reference_id(request.uomId, uoms, "Единица измерения") if request.uomId is not None else None
    await _check_product_pair(session, group_id, uom_id)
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
        product_group_id=group_id,
        uom_id=uom_id,
        org_id=org_id,
        period_start=request.periodStart,
        period_end=request.periodEnd,
        updater_user_id=editor.id,
    )
    session.add(row)
    await session.flush()
    return row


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
    labels: tuple[LabelMap, LabelMap, LabelMap] | None = None,
) -> tuple[object, object]:
    """Apply one cell; returns the journal's old/new wire values."""
    if field not in MAPPINGS_ROW_FIELDS:
        _invalid(f"Поле «{field}» недоступно для редактирования.")
    groups, uoms, orgs = labels if labels is not None else await _external_maps(session)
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
            parsed = await _reference_id(value, uoms, "Единица измерения")
        old = str(row.uom_id) if row.uom_id is not None else ""
    elif field in _REFERENCE_FIELDS:
        target_attr, _, label = _REFERENCE_FIELDS[field]
        parsed = await _reference_id(value, {"productGroupId": groups, "uomId": uoms, "orgId": orgs}[field], label)
        old = str(getattr(row, target_attr))
    else:
        parsed = _date(value, field)
        old = getattr(row, attr).isoformat()

    start = parsed if field == "periodStart" else row.period_start
    end = parsed if field == "periodEnd" else row.period_end
    _check_period(start, end)  # ty: ignore[invalid-argument-type]
    candidate_value = parsed if field == "userValue" else row.user_value
    candidate_group = parsed if field == "productGroupId" else row.product_group_id
    candidate_org = parsed if field == "orgId" else row.org_id
    if field == "productGroupId":
        # A group with no units (or one incompatible with the current unit)
        # clears the unit instead of blocking the edit.
        allowed = await _allowed_uom_ids(session, candidate_group)  # ty: ignore[invalid-argument-type]
        if allowed is not None and (row.uom_id is None or not any(_same_id(item, row.uom_id) for item in allowed)):
            row.uom_id = None
    elif field == "uomId":
        await _check_product_pair(
            session,
            candidate_group,  # ty: ignore[invalid-argument-type]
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
        session.add(
            ProductGroupMapping(
                id=row_id,
                user_value=str(value["userValue"]),
                product_group_id=UUID(str(value["productGroupId"])),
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
