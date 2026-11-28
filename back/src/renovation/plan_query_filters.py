"""
Renovation plan query filters, sort expressions and bounded window counts.

Pure SQL-building helpers extracted from ``plan_reads``; no writes, no HTTP.
``plan_reads`` re-exports the public names for every historical importer.
"""

from datetime import UTC, date, datetime, tzinfo
from decimal import Decimal, InvalidOperation
from typing import cast
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import String, and_, func, literal, or_
from sqlalchemy import false as sa_false
from sqlalchemy import select as sa_select
from sqlalchemy.orm.attributes import InstrumentedAttribute
from sqlalchemy.sql.elements import ColumnElement
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.auth.models import User
from src.raw_materials.service import CellValidationError
from src.renovation.form_schema import (
    RenovationFieldMeta,
    field_meta,
)
from src.renovation.models import RAsset
from src.renovation.plan import (
    RenovationPlan,
    RenovationPlanRow,
    RenovationReferenceValue,
)
from src.renovation.schemas import (
    RenovationColumnFilter,
    RenovationPlanRowsRead,
    RenovationSortColumn,
)
from src.renovation.service_common import (
    _ASSET_COLUMN_PROP,
    _PLAN_AUDIT_COLUMNS,
    _RENOVATION_ID_BAD_LABEL,
    _RENOVATION_ID_COLUMN,
    _RENOVATION_ID_OK_LABEL,
    _VIRTUAL_FIELDS,
    RenovationPlanStateError,
    _plan_audit_attr,
)


def _renovation_id_is_correct_condition(plan_id: UUID) -> ColumnElement[bool]:
    """
    Rows of a plan whose renovation ID (`work_or_repair_code`) is correct.

    With the generator off (`RENOVATION_ID_FORMULA_ENABLED`), a code is judged
    by uniqueness alone: a correct code is non-empty and appears exactly once in
    the plan. «Некорректные» therefore means an empty code or a duplicate — the
    two things that still block submit. The «Идентификационный код» header
    filter offers these two groups above the searchable concrete code list.
    """
    raw = col(RenovationPlanRow.work_or_repair_code)
    non_empty = raw.is_not(None) & (raw != "")
    duplicates = (
        select(raw)
        .where(col(RenovationPlanRow.plan_id) == plan_id, non_empty)
        .group_by(raw)
        .having(func.count() > 1)
        .subquery()
    )
    return non_empty & raw.not_in(sa_select(duplicates))


SUBMIT_ID_ISSUE_ROW_LIMIT = 10


def _submit_id_validation_error(
    incorrect: int,
    duplicates: int,
    incorrect_rows: list[int],
    duplicate_rows: list[int],
) -> RenovationPlanStateError:
    """Return a submit refusal naming the counts and the first offending rows."""

    def _rows(rows: list[int]) -> str:
        listed = ", ".join(str(position) for position in rows[:SUBMIT_ID_ISSUE_ROW_LIMIT])
        more = len(rows) - SUBMIT_ID_ISSUE_ROW_LIMIT
        return listed + (f" … (и ещё {more})" if more > 0 else "")

    problems: list[str] = []
    if incorrect:
        problems.append(f"некорректных идентификационных кодов — {incorrect} (строки: {_rows(incorrect_rows)})")
    if duplicates:
        problems.append(f"дублирующихся идентификационных кодов — {duplicates} (строки: {_rows(duplicate_rows)})")
    return RenovationPlanStateError(
        "План нельзя отправить на согласование: "
        + "; ".join(problems)
        + ". Исправьте идентификационные коды работ и повторите отправку."
    )


async def _plan_id_issues(
    session: AsyncSession,
    plan_id: UUID,
) -> tuple[int, int, list[int], list[int]]:
    """
    Collect the rows blocking submit: incorrect (empty) and duplicated work IDs.

    A row is «incorrect» when its stored `work_or_repair_code` is empty; a duplicate is a
    non-empty ID shared by more than one row — with the generator off
    (`RENOVATION_ID_FORMULA_ENABLED`) both are the user's own text and there is
    nothing else to check. Returns the exact counts plus the first
    `SUBMIT_ID_ISSUE_ROW_LIMIT` row positions («№») of each kind — `submit_plan`
    refuses to freeze the version while either count is non-zero.
    """
    raw = col(RenovationPlanRow.work_or_repair_code)
    position = col(RenovationPlanRow.position)
    plan_condition = col(RenovationPlanRow.plan_id) == plan_id
    empty_condition = raw.is_(None) | (raw == "")
    incorrect_rows = list(
        (
            await session.exec(
                select(position)
                .where(plan_condition, empty_condition)
                .order_by(position)
                .limit(SUBMIT_ID_ISSUE_ROW_LIMIT)
            )
        ).all()
    )
    incorrect = (
        await session.exec(select(func.count()).select_from(RenovationPlanRow).where(plan_condition, empty_condition))
    ).one()
    duplicate_ids = (
        select(raw).where(plan_condition, raw.is_not(None), raw != "").group_by(raw).having(func.count() > 1).subquery()
    )
    duplicates = (await session.exec(select(func.count()).select_from(duplicate_ids))).one()
    duplicate_rows = list(
        (
            await session.exec(
                select(position)
                .where(plan_condition, raw.in_(sa_select(duplicate_ids)))
                .order_by(position)
                .limit(SUBMIT_ID_ISSUE_ROW_LIMIT)
            )
        ).all()
    )
    return int(incorrect), int(duplicates), incorrect_rows, duplicate_rows


def _column_filter_condition(
    column_filter: RenovationColumnFilter,
    label_map: dict[UUID, str],
    plan_id: UUID | None = None,
    *,
    time_zone: str | None = None,
) -> ColumnElement[bool]:
    """
    Build the SQL condition for one header filter (a column facet selection).

    Display values map back to raw columns: reference labels → their ids; the
    synthetic asset column → rows whose asset name is among the kept names;
    booleans → Да/Нет; numbers → Decimals. `includeNulls` adds the empty bucket
    (NULL or empty string). An empty condition already covers "all kept" — the
    client omits a filter whose every value is kept.

    `plan_id` scopes the «Некорректные» bucket: a code is incorrect when it
    repeats INSIDE the plan, so the duplicate lookup must not see other plans.
    """
    column = column_filter.column
    if (column_filter.from_ is not None or column_filter.to is not None) and _plan_audit_attr(column) is None:
        # A MIN–MAX window is the shape of an INSTANT column only; the audit
        # columns are routed to their own branch below. Any other column is
        # filtered by VALUES, so a window here is a stale client — refuse it
        # instead of returning an empty match nobody can explain.
        message = f"Столбец «{column}» фильтруется по значениям, а не по диапазону."
        raise CellValidationError(message)
    if column == _RENOVATION_ID_COLUMN and column_filter.valueMode != "exact":
        # Preserve saved group filters; new concrete selections use exact mode.
        if plan_id is None:
            message = "Фильтр идентификационных кодов требует план."
            raise ValueError(message)
        correct = _renovation_id_is_correct_condition(plan_id)
        conditions: list[ColumnElement[bool]] = []
        codes: list[str] = []
        for value in column_filter.values:
            if value == _RENOVATION_ID_OK_LABEL:
                conditions.append(correct)
            elif value == _RENOVATION_ID_BAD_LABEL:
                conditions.append(~correct)
            else:
                codes.append(value)
        if codes:
            conditions.append(col(RenovationPlanRow.work_or_repair_code).in_(codes))
        if column_filter.includeNulls:
            raw = col(RenovationPlanRow.work_or_repair_code)
            conditions.append(raw.is_(None) | (raw == ""))
        return or_(*conditions) if conditions else sa_false()
    value_conditions: list[ColumnElement[bool]] = []
    if column == _ASSET_COLUMN_PROP:
        if column_filter.values:
            value_conditions.append(
                col(RenovationPlanRow.asset_id).in_(
                    sa_select(col(RAsset.id)).where(col(RAsset.name).in_(column_filter.values))
                )
            )
    elif (audit_attr := _plan_audit_attr(column)) is not None:
        # The audit trio's own rules: a MIN–MAX window for an instant column (a
        # value list would compare timestamps as text), the display name for the
        # editor. The generic branch below must not run for them.
        return _audit_filter_conditions(column, audit_attr, column_filter, time_zone=time_zone)
    else:
        meta = field_meta(column)
        if meta is None or meta.db_name in _VIRTUAL_FIELDS:
            message = f"Неизвестный столбец «{column}»."
            raise CellValidationError(message)
        raw = getattr(RenovationPlanRow, column)
        if meta.cell_type == "reference":
            kept = set(column_filter.values)
            ids = [value_id for value_id, label in label_map.items() if label in kept]
            if ids:
                value_conditions.append(raw.in_(ids))
        elif meta.cell_type == "boolean":
            if column_filter.values:
                value_conditions.append(raw.in_([value == "Да" for value in column_filter.values]))
        elif meta.cell_type == "number":
            numbers = [_facet_number(value) for value in column_filter.values]
            if numbers:
                value_conditions.append(raw.in_(numbers))
        elif meta.cell_type == "date":
            # The facet renders dates as ISO strings; asyncpg cannot compare a
            # date column to a varchar, so parse the selection back to dates.
            dates = [parsed for value in column_filter.values if (parsed := _facet_date(value)) is not None]
            if dates:
                value_conditions.append(raw.in_(dates))
        elif column_filter.values:
            # Text columns are stored as strings the facet echoes back verbatim,
            # so an exact IN match is enough.
            value_conditions.append(raw.in_(column_filter.values))
        if column_filter.includeNulls:
            # The «Пустые» bucket always covers NULL. An empty string lands in
            # the same bucket only for a textual column, where the facet
            # collapses both. Comparing a uuid/date/boolean/numeric column to
            # '' makes Postgres fail the cast and 500 the whole window, so the
            # empty-string branch is text-only.
            empty_bucket: ColumnElement[bool] = raw.is_(None)
            if isinstance(raw.property.columns[0].type, String):
                empty_bucket = empty_bucket | (raw == "")
            value_conditions.append(empty_bucket)
    if value_conditions:
        return or_(*value_conditions)
    # A filter that keeps nothing must match no row, never the whole table.
    return sa_false()


def _facet_field_kind(meta: RenovationFieldMeta | None) -> str:
    """
    Derive the search a column's facet accepts from the FIELD's own type.

    The filter must follow the field, never the other way round: the defect
    number is text since migration 0030, so «706179» is searched as a substring
    and a numeric window is refused — before, the client kept sending a range
    for a column that no longer held numbers.
    """
    if meta is None:
        return "text"
    if meta.cell_type == "number" or meta.is_calculated:
        return "range"
    if meta.cell_type in {"date", "datetime"}:
        return "datetime"
    return "text"


def _check_facet_search(kind: str, search_kind: str | None) -> str | None:
    """
    Refuse a search shape the column's type does not offer (no silent rewrite).

    No `search_kind` means the popover is loading its FIRST, unfiltered window —
    that request is valid for every column type. Treating it as a text search
    made the initial load of every number/date column a 422, so their option
    lists showed «Не удалось загрузить значения».
    """
    if search_kind is None:
        return None
    if search_kind == kind:
        return search_kind
    if kind == "text" and search_kind == "range":
        message = "Столбец фильтруется по тексту, а не по числовому диапазону."
    elif kind == "range" and search_kind == "text":
        message = "Столбец фильтруется по числовому диапазону, а не по тексту."
    else:
        message = "Столбец фильтруется по диапазону дат, а не по выбранному типу поиска."
    raise CellValidationError(message)


def _parse_instant(
    value: str | None,
    column: str,
    edge: str,
    time_zone: str | None = None,
) -> datetime | None:
    """
    Parse one bound of an instant window; a bad one is a 422, not «no bound».

    A bound WITHOUT an offset is LOCAL time — it is what the picker shows and what
    the cells print — so it is read in the CLIENT's zone (`time_zone`, the
    browser's IANA name) and falls back to UTC when the client sent none. Reading
    it as UTC shifted every window by the zone offset, which made «с 15.10.2026
    00:00» miss the rows the user was looking at.
    """
    if value is None or value == "":
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        message = f"Некорректное значение {edge} диапазона столбца «{column}»."
        raise CellValidationError(message) from error
    if parsed.tzinfo is not None:
        return parsed
    zone = _client_zone(time_zone)
    return parsed.replace(tzinfo=zone)


def _client_zone(name: str | None) -> tzinfo:
    """Resolve the client's zone by its IANA name (UTC when absent or unknown)."""
    if not name:
        return UTC
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError, ValueError:
        return UTC


def _audit_filter_conditions(
    column: str,
    attribute: InstrumentedAttribute[object],
    column_filter: RenovationColumnFilter,
    *,
    time_zone: str | None = None,
) -> ColumnElement[bool]:
    """
    Build the SQL condition of one audit-column filter (see `_PLAN_AUDIT_COLUMNS`).

    An INSTANT column carries a MIN–MAX window and the server matches the ROWS
    between the two ends (both inclusive) — it has no value list to compare with,
    because every row carries its own timestamp. `updatedBy` keeps the ordinary
    value-list filter: the editor's display name, resolved back to the user id.

    The window's two ends are AND-ed (both must hold); «Пустые» is OR-ed with
    that condition, exactly like a value list keeps «any of the kept names».
    """
    column_expr = col(attribute)
    if column in _PLAN_AUDIT_COLUMNS:
        # The bounds arrive as TEXT and are parsed here: a bad one is a 422 with a
        # message, never a 500 over the whole window nor a silently dropped bound
        # (which showed the entire plan).
        start = _parse_instant(column_filter.from_, column, "начала", time_zone)
        end = _parse_instant(column_filter.to, column, "конца", time_zone)
        bounds: list[ColumnElement[bool]] = []
        if start is not None:
            bounds.append(column_expr >= start)
        if end is not None:
            bounds.append(column_expr <= end)
        # Both ends must hold: AND over the bounds, never OR.
        keep = and_(*bounds) if bounds else sa_false()
    elif column_filter.values:
        keep = column_expr.in_(sa_select(col(User.id)).where(col(User.name).in_(column_filter.values)))
    else:
        # A filter that keeps nothing must match no row, never the whole table.
        keep = sa_false()
    if column_filter.includeNulls:
        return or_(keep, column_expr.is_(None))
    return keep


def _facet_minute(value: str) -> datetime | None:
    """
    Parse a facet's instant value back to a UTC minute (None when not ISO).

    The facet renders `createdAt`/`updatedAt` as ISO text WITHOUT a zone
    (`2026-02-03T10:45`), so it is read as UTC — the same clock the column is
    stored in — and truncated to the minute it names.
    """
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).replace(second=0, microsecond=0)


def _facet_number(value: str) -> Decimal | None:
    """
    Parse a facet display number back to a Decimal (None when not numeric).

    Accepts both the RU form ("1 234,5") and a plain/exponential one
    ("1.00001E+6", "1000005") — a number column's facets may be rendered by the
    client, so nothing guarantees the display spelling here.
    """
    text = value.replace("\u00a0", "").replace("\u202f", "").replace(" ", "").replace(",", ".")
    try:
        return Decimal(text)
    except InvalidOperation, ValueError:
        return None


def _number_or_zero(value: str) -> Decimal:
    """Return the numeric sort key of a facet value (non-numeric text sorts as zero)."""
    parsed = _facet_number(value)
    return parsed if parsed is not None else Decimal(0)


def _facet_date(value: str) -> date | None:
    """Parse a facet display date back to a date (None when not ISO)."""
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _facet_matches_search(
    value: str,
    *,
    kind: str,
    query: str | None,
    minimum: float | None,
    maximum: float | None,
    time_zone: str | None = None,
) -> bool:
    """Apply a facet search before pagination, using the displayed bucket value."""
    if kind == "text":
        return (query or "").casefold() in value.casefold()
    if kind == "range":
        comparable = _facet_number(value)
    elif kind == "datetime":
        try:
            parsed_datetime = datetime.fromisoformat(value)
            if parsed_datetime.tzinfo is None:
                parsed_datetime = parsed_datetime.replace(tzinfo=UTC if "T" in value else _client_zone(time_zone))
            comparable = parsed_datetime.timestamp() * 1000
        except ValueError:
            parsed_date = _facet_date(value)
            comparable = (
                datetime.combine(parsed_date, datetime.min.time(), tzinfo=_client_zone(time_zone)).timestamp() * 1000
                if parsed_date is not None
                else None
            )
    else:
        return False
    if comparable is None:
        return False
    if minimum is not None and comparable < minimum:
        return False
    return not (maximum is not None and comparable > maximum)


def _plan_row_condition(
    plan: RenovationPlan,
    assets: list[RAsset],
    *,
    asset_name: str | None,
    filters: list[RenovationColumnFilter] | None,
    label_map: dict[UUID, str],
    position_from: int | None,
    position_to: int | None,
    time_zone: str | None = None,
) -> ColumnElement[bool]:
    """Build the SQL scope of a plan read: visible assets plus header/position filters."""
    asset_ids = [asset.id for asset in assets]
    if asset_name is not None:
        asset_ids = [asset.id for asset in assets if asset.name == asset_name]
    condition = col(RenovationPlanRow.plan_id) == plan.id
    if asset_name is not None:
        condition = condition & col(RenovationPlanRow.asset_id).in_(asset_ids)
    else:
        condition = condition & (
            col(RenovationPlanRow.asset_id).in_(asset_ids)
            | (col(RenovationPlanRow.asset_id).is_(None) & literal(bool(asset_ids)))
        )
    for column_filter in filters or []:
        condition = condition & _column_filter_condition(column_filter, label_map, plan.id, time_zone=time_zone)
    if position_from is not None:
        condition = condition & (col(RenovationPlanRow.position) >= position_from)
    if position_to is not None:
        condition = condition & (col(RenovationPlanRow.position) <= position_to)
    return condition


def _plan_sort_expression(
    column: str,
) -> ColumnElement[object]:
    """
    Return the display value used to order one plan column.

    Reference columns are stored as UUIDs but displayed as catalog labels. A
    correlated scalar lookup keeps ordering identical to what the grid shows
    without loading the plan into Python. Text values use a lower-case key for
    case-insensitive ordering; the raw value remains a deterministic tie-break.
    """
    if column == _ASSET_COLUMN_PROP:
        return cast("ColumnElement[object]", RAsset.name)
    if (audit_attr := _plan_audit_attr(column)) is not None:
        if column == "updatedBy":
            return cast(
                "ColumnElement[object]",
                sa_select(col(User.name))
                .where(col(User.id) == col(audit_attr))
                .correlate(RenovationPlanRow)
                .scalar_subquery(),
            )
        return cast("ColumnElement[object]", col(audit_attr))
    meta = field_meta(column)
    if meta is None or meta.db_name in _VIRTUAL_FIELDS:
        message = f"Неизвестный столбец «{column}»."
        raise CellValidationError(message)
    raw = cast("ColumnElement[object]", getattr(RenovationPlanRow, meta.db_name))
    if meta.cell_type == "reference":
        return cast(
            "ColumnElement[object]",
            sa_select(col(RenovationReferenceValue.label))
            .where(col(RenovationReferenceValue.id) == raw)
            .correlate(RenovationPlanRow)
            .scalar_subquery(),
        )
    return raw


def _plan_order_by(
    sorting: list[RenovationSortColumn] | None,
) -> list[ColumnElement[object]]:
    """Build stable SQL ordering for the remote plan window."""
    order: list[ColumnElement[object]] = []
    for item in sorting or []:
        expression = _plan_sort_expression(item.column)
        meta = field_meta(item.column)
        is_text = item.column in {_ASSET_COLUMN_PROP, "updatedBy"} or (
            meta is not None and meta.cell_type in {"text", "reference"}
        )
        key = func.lower(expression) if is_text else expression
        ordered = key.asc().nulls_last() if item.order == "asc" else key.desc().nulls_last()
        order.append(cast("ColumnElement[object]", ordered))
        # Case-insensitive keys can tie; raw text gives a stable, repeatable
        # order before the final plan position tie-break below.
        if is_text:
            raw = _plan_sort_expression(item.column)
            order.append(
                cast(
                    "ColumnElement[object]",
                    raw.asc().nulls_last() if item.order == "asc" else raw.desc().nulls_last(),
                )
            )
    order.append(cast("ColumnElement[object]", col(RenovationPlanRow.position).asc()))
    order.append(cast("ColumnElement[object]", col(RenovationPlanRow.id).asc()))
    return order


async def _window_anchor_position(
    session: AsyncSession,
    *,
    row_condition: ColumnElement[bool],
    offset: int,
    positions_are_dense: bool,
) -> int | None:
    """
    Return the `position` of the row just before a window's first row.

    The window is addressed by its index in the FILTERED scope, so the anchor is
    "the row at index offset-1". Only a scope verified to contain every integer
    position from 1 through its row count can use offset as its position.

    `None` means the offset is past the last matching row.
    """
    if positions_are_dense:
        return offset
    anchor = (
        await session.exec(
            select(col(RenovationPlanRow.position))
            .where(row_condition)
            .order_by(col(RenovationPlanRow.position))
            .offset(offset - 1)
            .limit(1)
        )
    ).first()
    return int(anchor) if anchor is not None else None


async def _count_plan_scope(
    session: AsyncSession,
    plan_id: UUID,
    row_condition: ColumnElement[bool],
    anchor_position: int | None = None,
) -> tuple[int, int, bool, int | None]:
    """Count only this plan and verify dense positions in the same aggregate."""
    position = col(RenovationPlanRow.position)
    anchor_count = (
        func.count().filter(row_condition & (position < anchor_position))
        if anchor_position is not None
        else literal(None)
    )
    total, total_all, minimum, maximum, anchor_offset = (
        await session.exec(  # ty: ignore[no-matching-overload]
            sa_select(
                func.count().filter(row_condition),
                func.count(),
                func.min(position),
                func.max(position),
                anchor_count,
            )
            .select_from(RenovationPlanRow)
            .where(col(RenovationPlanRow.plan_id) == plan_id)
        )
    ).one()
    # (plan_id, position) is unique. These bounds prove there are no gaps.
    dense = total == total_all and minimum == 1 and maximum == total_all
    return int(total), int(total_all), dense, None if anchor_offset is None else int(anchor_offset)


def _empty_plan_window(
    plan: RenovationPlan,
    *,
    baseline_boundary: int | None,
    total: int,
    total_all: int,
    anchor_offset: int | None,
) -> RenovationPlanRowsRead:
    """Return the plan header with no rows — an offset past the last matching row."""
    return RenovationPlanRowsRead(
        id=plan.id,
        state=plan.state.value,
        baselineGeneration=plan.baseline_generation,
        updatedAt=plan.updated_at,
        updatedBy=plan.updated_by,
        rows=[],
        total=total,
        baselineBoundary=baseline_boundary,
        totalAll=total_all,
        anchorOffset=anchor_offset,
    )


_SUMMARY_EXCLUDED_FIELDS = frozenset(
    {
        "defect_list_or_bill_of_quantities_number",  # «Дефектная ведомость/ВОР №»
        "work_duration_days",  # «Продолжительность, дни»
        "adjustment_work_volume_unit",  # «Физические объемы работ» — «Ед. изм.»
        "adjustment_work_volume_quantity",  # «Физические объемы работ» — «Количество»
        "em_contracting_cs_pct",  # «Статус готовности МТР…» — «Централизованная поставка»
        "equipment_materials_contracting_direct_supply_readiness_percent",  # «Статус готовности МТР…» — «Прямая поставка»
        "em_delivery_cs_pct",  # «Статус готовности МТР…» — «Централизованная поставка»
        "equipment_materials_delivery_direct_supply_readiness_percent",  # «Статус готовности МТР…» — «Прямая поставка»
        "contractor_equipment_materials_supply_readiness_percent",  # «Статус готовности МТР…» — «Поставка оборудования и МТР Подрядчика»
    }
)
