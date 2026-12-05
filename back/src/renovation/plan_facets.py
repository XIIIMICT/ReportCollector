"""
Renovation plan facet values and search.

The facet read and its SQL helpers extracted from ``plan_reads``; all query
filtering primitives live in ``plan_query_filters``. ``plan_reads`` re-exports
``read_plan_facets`` for every historical importer.
"""

from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, Numeric, Text, and_, case, func
from sqlalchemy import cast as sa_cast
from sqlalchemy import inspect as sa_inspect
from sqlalchemy import select as sa_select
from sqlalchemy.sql.elements import ColumnElement
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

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
    RPlanState,
)
from src.renovation.plan_query_filters import (
    _check_facet_search,
    _facet_field_kind,
    _plan_row_condition,
)
from src.renovation.schemas import (
    RenovationColumnFilter,
    RenovationFacetsRead,
    RenovationFacetValueRead,
)
from src.renovation.service_common import (
    _ASSET_COLUMN_PROP,
    _ERR_PLAN_NOT_FOUND,
    _PLAN_AUDIT_COLUMNS,
    _VIRTUAL_FIELDS,
    _plan_audit_attr,
    _reference_labels,
)

from .errors import RenovationPlanNotFoundError
from .plan_aggregates import count_plan_aggregate_groups
from .plan_queries import _plan_by_state


async def read_plan_facets(
    session: AsyncSession,
    assets: list[RAsset],
    *,
    column: str,
    plan_id: UUID | None = None,
    state: RPlanState = RPlanState.WORKING,
    asset_name: str | None = None,
    offset: int = 0,
    limit: int = 200,
    search_kind: str | None = None,
    search_query: str | None = None,
    search_min: float | None = None,
    search_max: float | None = None,
    search_timezone: str | None = None,
    filters: list[RenovationColumnFilter] | None = None,
) -> RenovationFacetsRead:
    """
    Distinct display values of one plan column (the header-filter options).

    Mirrors `read_plan_rows` scope: the caller's assets, optionally narrowed to
    one asset. Values are the same strings the grid shows (references resolved
    to labels, dates ISO, numbers rendered by the client). NULL and empty string
    collapse into one «Пустые» bucket, reported via `hasNulls` and excluded from
    the sorted window; `total` counts the distinct non-empty values across the
    whole filtered plan after the optional search, so the window (offset/limit)
    can be lazy-loaded without losing matches.

    The SEARCH shape follows the field's own type (`_facet_field_kind`): text
    columns take a substring query, numeric ones the MIN–MAX window, dates the
    date window. A request that names another shape is refused rather than
    quietly rewritten, so a stale client cannot ask for a number range on a
    column that stopped holding numbers.
    """
    if column in _PLAN_AUDIT_COLUMNS:
        # An INSTANT column has no usable option list: every row carries its own
        # timestamp, so the popover asks for a MIN–MAX window instead and the
        # rows are matched server-side (see `_audit_filter_conditions`).
        message = f"Столбец «{column}» фильтруется по диапазону, а не по значениям."
        raise CellValidationError(message)
    # «Тип строки» is virtual: its two options are the detail rows and the
    # synthesized aggregate rows, not values of a physical column. Keep `meta`
    # None so the facet search stays textual (the field itself is marked
    # calculated, which would otherwise ask for a numeric range).
    is_row_type_column = column == "__row_type"
    is_asset_column = column == _ASSET_COLUMN_PROP
    is_audit_column = _plan_audit_attr(column) is not None
    meta: RenovationFieldMeta | None = None
    if not (is_row_type_column or is_asset_column or is_audit_column):
        resolved = field_meta(column)
        if resolved is None or resolved.db_name in _VIRTUAL_FIELDS:
            message = f"Неизвестный столбец «{column}»."
            raise CellValidationError(message)
        meta = resolved
    search_kind = _check_facet_search(_facet_field_kind(meta), search_kind)

    if plan_id is not None:
        plan = await session.get(RenovationPlan, plan_id)
        if plan is None:
            raise _ERR_PLAN_NOT_FOUND
    else:
        plan = await _plan_by_state(session, state)
        if plan is None:
            error = RenovationPlanNotFoundError(f"Нет плана в состоянии «{state.value}».")
            raise error

    label_map = await _reference_labels(session)
    if is_row_type_column:
        preceding = []
        for item in filters or []:
            if item.column == column:
                break
            preceding.append(item)
        row_condition = _plan_row_condition(
            plan,
            assets,
            asset_name=asset_name,
            filters=preceding,
            label_map=label_map,
            position_from=None,
            position_to=None,
            time_zone=search_timezone,
        )
        detail_count = int(
            (await session.exec(select(func.count()).select_from(RenovationPlanRow).where(row_condition))).one()
        )
        aggregate_count = await count_plan_aggregate_groups(session, assets, plan_id=plan.id, state=state)
        options = [("Обычная", detail_count), ("Агрегирующая", aggregate_count)]
        folded_query = (search_query or "").casefold()
        selected = [(value, count) for value, count in options if not folded_query or folded_query in value.casefold()]
        page = selected[offset : offset + limit]
        return RenovationFacetsRead(
            column=column,
            values=[RenovationFacetValueRead(value=value, count=count) for value, count in page],
            total=len(selected),
            rowCount=sum(count for _, count in selected),
            hasNulls=False,
            nullCount=0,
        )

    # Only preceding filters constrain the option list. The current and later
    # filters must not hide choices when the user edits an earlier step.
    preceding = []
    for item in filters or []:
        if item.column == column:
            break
        preceding.append(item)
    row_condition = _plan_row_condition(
        plan,
        assets,
        asset_name=asset_name,
        filters=preceding,
        label_map=label_map,
        position_from=None,
        position_to=None,
        time_zone=search_timezone,
    )

    # Group in SQL by the raw column; references/asset need the joined tables or
    # the label map. Booleans and numbers are stringified in Python afterwards.
    # Every facet — including the unique work-code column — is grouped, searched,
    # sorted, counted and paginated in PostgreSQL. The display bucket is computed
    # once as a SQL expression, so a high-cardinality column never materializes
    # its distinct values in Python.
    display_expr, needs_reference_join = _facet_display_sql(column, meta, is_asset_column)
    base = sa_select(display_expr.label("display"), func.count().label("rows")).select_from(RenovationPlanRow)
    if is_asset_column:
        base = base.outerjoin(RAsset, col(RAsset.id) == col(RenovationPlanRow.asset_id))
    elif needs_reference_join:
        base = base.outerjoin(
            RenovationReferenceValue, col(RenovationReferenceValue.id) == col(getattr(RenovationPlanRow, column))
        )
    base = base.where(row_condition).group_by(display_expr).subquery()

    folded = _facet_casefold_sql(base.c.display)
    search_condition = _facet_search_condition(
        folded, base.c.display, search_kind, search_query, search_min, search_max, search_timezone
    )

    def keep(display_column: Any) -> Any:  # noqa: ANN401
        condition = display_column.is_not(None)
        if search_condition is not None:
            # Rebuild the search against the outer alias when needed.
            if display_column is base.c.display:
                return and_(condition, search_condition)
            folded_outer = _facet_casefold_sql(display_column)
            outer_search = _facet_search_condition(
                folded_outer, display_column, search_kind, search_query, search_min, search_max, search_timezone
            )
            return and_(condition, outer_search) if outer_search is not None else condition
        return condition

    # ONE grouped scan. Window functions compute the three totals over ALL
    # buckets (including the empty one) before the outer WHERE picks the page.
    totals = sa_select(
        base.c.display.label("display"),
        base.c.rows.label("rows"),
        func.count().filter(keep(base.c.display)).over().label("total"),
        func.coalesce(func.sum(base.c.rows).filter(keep(base.c.display)).over(), 0).label("matching"),
        func.coalesce(func.sum(base.c.rows).filter(base.c.display.is_(None)).over(), 0).label("null_count"),
    ).subquery("facet_totals")
    if meta is not None and meta.cell_type == "number":
        sort_keys = (
            _facet_numeric_sql(_facet_casefold_sql(totals.c.display)),
            _facet_casefold_sql(totals.c.display).collate("C"),
        )
    else:
        sort_keys = (
            _facet_casefold_sql(totals.c.display).collate("C"),
            totals.c.display.collate("C"),
        )
    page_query = (
        sa_select(totals.c.display, totals.c.rows, totals.c.total, totals.c.matching, totals.c.null_count)
        .where(keep(totals.c.display))
        .order_by(*sort_keys)
        .offset(offset)
        .limit(limit)
    )
    window = (await session.exec(page_query)).all()
    if window:
        total, matching_rows, null_count = window[0][2], window[0][3], window[0][4]
    else:
        # An empty page still needs exact counts: one extra grouped scan only in
        # this rare case, never on a normal request.
        total, matching_rows, null_count = (
            await session.exec(  # ty: ignore[no-matching-overload]
                sa_select(
                    func.count().filter(keep(base.c.display)),
                    func.coalesce(func.sum(base.c.rows).filter(keep(base.c.display)), 0),
                    func.coalesce(func.sum(base.c.rows).filter(base.c.display.is_(None)), 0),
                )
            )
        ).one()
    return RenovationFacetsRead(
        column=column,
        values=[RenovationFacetValueRead(value=value, count=int(count)) for value, count, *_ in window],
        total=int(total),
        rowCount=int(matching_rows) + null_count,
        hasNulls=bool(null_count),
        nullCount=null_count,
    )


_FACET_NUMERIC_RE = r"^-?[0-9]+(\.[0-9]+)?([Ee][+-]?[0-9]+)?$"


def _facet_text_sql(value: Any) -> Any:  # noqa: ANN401
    """Empty strings belong to the same «Пустые» bucket as NULL."""
    text = sa_cast(value, Text)
    return case((text == "", None), else_=text)


def _facet_casefold_sql(value: ColumnElement[str]) -> ColumnElement[str]:
    """Casefold equivalent: `lower` covers Cyrillic/Latin, ß/ẞ expand to ss."""
    lowered = func.lower(value)
    return func.replace(func.replace(lowered, "ẞ", "ss"), "ß", "ss")


def _facet_numeric_sql(value: ColumnElement[str]) -> ColumnElement[Decimal | None]:
    """Parse a facet display string as a number, NULL for non-numeric text."""
    text = func.replace(func.replace(func.replace(value, "\u00a0", ""), "\u202f", ""), " ", "")
    text = func.replace(text, ",", ".")
    return case((text.op("~")(_FACET_NUMERIC_RE), sa_cast(text, Numeric)), else_=None)


def _facet_milliseconds_sql(value: ColumnElement[str], time_zone: str | None) -> ColumnElement[float | None]:
    """Epoch milliseconds of a facet display date/minute (UTC for minute values)."""
    minute = sa_cast(
        func.extract("epoch", func.to_timestamp(value, 'YYYY-MM-DD"T"HH24:MI').op("AT TIME ZONE")("UTC")), Numeric
    )
    day = sa_cast(
        func.extract("epoch", func.to_timestamp(value, "YYYY-MM-DD").op("AT TIME ZONE")(time_zone or "UTC")),
        Numeric,
    )
    return case((value.contains("T"), minute * 1000), else_=day * 1000)


def _facet_search_condition(
    folded: ColumnElement[str],
    display: ColumnElement[str],
    kind: str | None,
    query: str | None,
    minimum: float | None,
    maximum: float | None,
    time_zone: str | None,
) -> ColumnElement[bool] | None:
    """Apply the same search semantics as `_facet_matches_search` in SQL."""
    if kind is None:
        return None
    if kind == "text":
        return folded.contains((query or "").casefold(), autoescape=True)
    comparable = _facet_numeric_sql(folded) if kind == "range" else _facet_milliseconds_sql(display, time_zone)
    conditions = []
    if minimum is not None:
        conditions.append(comparable >= minimum)
    if maximum is not None:
        conditions.append(comparable <= maximum)
    return and_(comparable.is_not(None), *conditions) if conditions else comparable.is_not(None)


def _facet_display_sql(column: str, meta: RenovationFieldMeta | None, is_asset_column: bool) -> tuple[Any, bool]:
    """Build the display-bucket expression and whether a reference join is needed."""
    if is_asset_column:
        raw = col(RAsset.name)
    elif column == "updatedBy":
        raw = sa_inspect(RenovationPlanRow).attrs._updater_name  # noqa: SLF001
    else:
        raw = col(getattr(RenovationPlanRow, column))
    if meta is None:
        return _facet_text_sql(raw), False
    if column in _PLAN_AUDIT_COLUMNS:
        return func.to_char(raw.op("AT TIME ZONE")("UTC"), 'YYYY-MM-DD"T"HH24:MI'), False
    if meta.cell_type == "reference":
        return col(RenovationReferenceValue.label), True
    if meta.cell_type == "boolean":
        return case((raw.is_(None), None), (raw.is_(True), "Да"), else_="Нет"), False
    if meta.cell_type == "number":
        whole = sa_cast(sa_cast(raw, BigInteger), Text)
        fraction = func.rtrim(func.rtrim(sa_cast(raw, Text), "0"), ".")
        return case((raw.is_(None), None), (raw == func.trunc(raw), whole), else_=fraction), False
    if meta.cell_type == "date":
        return sa_cast(raw, Text), False
    return _facet_text_sql(raw), False
