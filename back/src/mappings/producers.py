"""Read and write models of «Мэппинги продуктов и производителей»."""

from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.collab.locking import project_write

if TYPE_CHECKING:
    from src.auth.models import User

from .constants import MAPPINGS_PRODUCER_ROW_FIELDS, MAPPINGS_PROJECT_KEY, MAPPINGS_SOURCE_SCHEMA
from .dictionaries import _qualified, deleted_label
from .errors import MappingsSourceUnavailableError
from .models import ProductProducerMapping
from .rows import _check_period, _date, _invalid, _label_map, _missing, _parse_reference_id, _reference_id
from .schemas import ProductProducerMappingCreateRequest, ProductProducerMappingRowRead

_FIELD_TO_ATTR = {
    "productId": "product_id",
    "resellerId": "reseller_id",
    "actualProducerId": "actual_producer_id",
    "periodStart": "period_start",
    "periodEnd": "period_end",
}
_REFERENCE_FIELDS = {
    "productId": ("products", "Продукт"),
    "resellerId": ("orgs", "Продавец"),
    "actualProducerId": ("orgs", "Реальный производитель"),
}

LabelMap = dict[UUID, tuple[str, bool]]


async def _require_tables(session: AsyncSession) -> None:
    """Require the new table's FK targets (`dict.products`, `dict.orgs`)."""
    tables = ("products", "orgs")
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


async def _product_label_map(session: AsyncSession, ids: list[UUID] | None = None) -> LabelMap:
    """`{id: («Полное наименование (код)», soft_deleted)}` from dict.products."""
    scope = " WHERE id = ANY(CAST(:ids AS uuid[]))" if ids is not None else ""
    rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            text(
                f"SELECT id, code, fullname, deleted_at FROM {_qualified(MAPPINGS_SOURCE_SCHEMA, 'products')}{scope}"  # noqa: S608 — whitelisted identifier
            ),
            params={"ids": ids} if ids is not None else None,
        )
    ).all()
    return {UUID(str(row.id)): (f"{row.fullname} ({row.code})", row.deleted_at is not None) for row in rows}


async def _external_maps(
    session: AsyncSession,
    *,
    product_ids: list[UUID] | None = None,
    org_ids: list[UUID] | None = None,
) -> tuple[LabelMap, LabelMap]:
    """Products and active organizations, read once per page or validation."""
    await _require_tables(session)
    return await _product_label_map(session, product_ids), await _label_map(session, "orgs", "prefix_ru", org_ids)


def _row_read(
    row: ProductProducerMapping,
    products: LabelMap,
    orgs: LabelMap,
) -> ProductProducerMappingRowRead:
    product = products.get(row.product_id)
    reseller = orgs.get(row.reseller_id)
    producer = orgs.get(row.actual_producer_id)
    return ProductProducerMappingRowRead(
        id=row.id,
        productId=row.product_id,
        productName=deleted_label(*product) if product is not None else "",
        resellerId=row.reseller_id,
        resellerPrefixRu=deleted_label(*reseller) if reseller is not None else "",
        actualProducerId=row.actual_producer_id,
        actualProducerPrefixRu=deleted_label(*producer) if producer is not None else "",
        periodStart=row.period_start,
        periodEnd=row.period_end,
        createdAt=row.created_at,
        updatedAt=row.updated_at,
        updatedBy=getattr(row, "updated_by", "") or "",
    )


def mapping_snapshot(row: ProductProducerMapping) -> dict[str, Any]:
    """Serializable row state for the create/delete journal actions."""
    return {
        "id": str(row.id),
        "productId": str(row.product_id),
        "resellerId": str(row.reseller_id),
        "actualProducerId": str(row.actual_producer_id),
        "periodStart": row.period_start.isoformat(),
        "periodEnd": row.period_end.isoformat(),
    }


async def read_mapping_rows(session: AsyncSession) -> list[ProductProducerMappingRowRead]:
    """Return the whole table in a stable order with labels from `dict`."""
    products, orgs = await _external_maps(session)
    rows = (
        await session.exec(
            select(ProductProducerMapping).order_by(
                col(ProductProducerMapping.product_id),
                col(ProductProducerMapping.period_start),
                col(ProductProducerMapping.id),
            )
        )
    ).all()
    return [_row_read(row, products, orgs) for row in rows]


async def read_mapping_row(session: AsyncSession, row_id: UUID) -> ProductProducerMappingRowRead:
    """Return one row with its resolved labels."""
    row = await session.get(ProductProducerMapping, row_id)
    if row is None:
        _missing("Строка мэппинга не найдена.")
    products, orgs = await _external_maps(
        session, product_ids=[row.product_id], org_ids=[row.reseller_id, row.actual_producer_id]
    )
    return _row_read(row, products, orgs)


def _check_distinct(reseller_id: UUID, producer_id: UUID) -> None:
    if reseller_id == producer_id:
        _invalid("Продавец и реальный производитель должны быть разными активами.")


async def _check_no_overlap(
    session: AsyncSession,
    *,
    product_id: UUID,
    actual_producer_id: UUID,
    start: date,
    end: date,
    exclude_id: UUID | None = None,
) -> None:
    """Reject periods that overlap or TOUCH for the same product + producer."""
    query = select(col(ProductProducerMapping.id)).where(
        col(ProductProducerMapping.product_id) == product_id,
        col(ProductProducerMapping.actual_producer_id) == actual_producer_id,
        col(ProductProducerMapping.period_start) <= end,
        col(ProductProducerMapping.period_end) >= start,
    )
    if exclude_id is not None:
        query = query.where(col(ProductProducerMapping.id) != exclude_id)
    if (await session.exec(query.limit(1))).first() is not None:
        _invalid("Период пересекается или касается другого периода для этого продукта и производителя.")


@project_write(MAPPINGS_PROJECT_KEY, exclusive=True)
async def create_mapping(
    session: AsyncSession,
    *,
    request: ProductProducerMappingCreateRequest,
    editor: User,
) -> tuple[ProductProducerMapping, ProductProducerMappingRowRead]:
    """Insert a complete row after validating references, actives and period."""
    products, orgs = await _external_maps(
        session,
        product_ids=[request.productId],
        org_ids=[request.resellerId, request.actualProducerId],
    )
    _check_period(request.periodStart, request.periodEnd)
    product_id = await _reference_id(request.productId, products, "Продукт")
    reseller_id = await _reference_id(request.resellerId, orgs, "Продавец")
    producer_id = await _reference_id(request.actualProducerId, orgs, "Реальный производитель")
    _check_distinct(reseller_id, producer_id)
    await _check_no_overlap(
        session,
        product_id=product_id,
        actual_producer_id=producer_id,
        start=request.periodStart,
        end=request.periodEnd,
    )
    row = ProductProducerMapping(
        id=uuid4(),
        product_id=product_id,
        reseller_id=reseller_id,
        actual_producer_id=producer_id,
        period_start=request.periodStart,
        period_end=request.periodEnd,
        updater_user_id=editor.id,
    )
    session.add(row)
    await session.flush()
    return row, _row_read(row, products, orgs)


@project_write(MAPPINGS_PROJECT_KEY, exclusive=False)
async def delete_mapping(session: AsyncSession, *, row_id: UUID) -> dict[str, Any]:
    """Delete one row; the caller journals its snapshot as an existence action."""
    row = await session.get(ProductProducerMapping, row_id)
    if row is None:
        _missing("Строка мэппинга не найдена.")
    snapshot = mapping_snapshot(row)
    await session.delete(row)
    await session.flush()
    return snapshot


async def _apply_value(
    session: AsyncSession,
    *,
    row: ProductProducerMapping,
    field: str,
    value: object,
    editor: User,
) -> tuple[object, object]:
    """Apply one cell; return the journal's old/new wire values."""
    if field not in MAPPINGS_PRODUCER_ROW_FIELDS:
        _invalid(f"Поле «{field}» недоступно для редактирования.")
    await _require_tables(session)
    attr = _FIELD_TO_ATTR[field]

    if field in _REFERENCE_FIELDS:
        table, label = _REFERENCE_FIELDS[field]
        ref_id = _parse_reference_id(value, label)
        candidates = (
            await _product_label_map(session, [ref_id])
            if table == "products"
            else await _label_map(session, "orgs", "prefix_ru", [ref_id])
        )
        parsed: object = await _reference_id(ref_id, candidates, label)
        old: object = str(getattr(row, attr))
    else:
        parsed = _date(value, field)
        old = getattr(row, attr).isoformat()

    candidate_product = parsed if field == "productId" else row.product_id
    candidate_reseller = parsed if field == "resellerId" else row.reseller_id
    candidate_producer = parsed if field == "actualProducerId" else row.actual_producer_id
    _check_distinct(candidate_reseller, candidate_producer)  # ty: ignore[invalid-argument-type]
    start = parsed if field == "periodStart" else row.period_start
    end = parsed if field == "periodEnd" else row.period_end
    _check_period(start, end)  # ty: ignore[invalid-argument-type]
    await _check_no_overlap(
        session,
        product_id=candidate_product,  # ty: ignore[invalid-argument-type]
        actual_producer_id=candidate_producer,  # ty: ignore[invalid-argument-type]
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
    row = await session.get(ProductProducerMapping, row_id)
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
            row = await session.get(ProductProducerMapping, row_id)
            if row is not None:
                await session.delete(row)
                await session.flush()
            return
        if not isinstance(value, dict):
            _invalid("Некорректное действие над строкой мэппинга.")
        await _check_no_overlap(
            session,
            product_id=UUID(str(value["productId"])),
            actual_producer_id=UUID(str(value["actualProducerId"])),
            start=date.fromisoformat(str(value["periodStart"])),
            end=date.fromisoformat(str(value["periodEnd"])),
            exclude_id=row_id,
        )
        session.add(
            ProductProducerMapping(
                id=row_id,
                product_id=UUID(str(value["productId"])),
                reseller_id=UUID(str(value["resellerId"])),
                actual_producer_id=UUID(str(value["actualProducerId"])),
                period_start=date.fromisoformat(str(value["periodStart"])),
                period_end=date.fromisoformat(str(value["periodEnd"])),
                updater_user_id=editor.id,
            )
        )
        await session.flush()
        return
    row = await session.get(ProductProducerMapping, row_id)
    if row is None:
        _missing("Строка мэппинга не найдена.")
    await _apply_value(session, row=row, field=field, value=value, editor=editor)
