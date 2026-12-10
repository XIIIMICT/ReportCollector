"""
Renovation plan streaming export reads.

Scope/query/totals/stamp helpers and the two public export entry points extracted
from ``plan_reads``. ``plan_reads`` re-exports them for every historical importer.
"""

import asyncio
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from dataclasses import field as dataclasses_field
from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy import Column, func, literal
from sqlalchemy import select as sa_select
from sqlalchemy.sql import Select
from sqlalchemy.sql.elements import ColumnElement
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.common.export import INLINE_EXPORT_MAX_ROWS
from src.renovation.form_schema import (
    CHILD_COUNT_FIELD,
    ROW_TYPE_FIELD,
    field_metas,
    formula_engine,
)
from src.renovation.models import RAsset, RBlock
from src.renovation.plan import (
    RenovationPlan,
    RenovationPlanRow,
    RPlanState,
)
from src.renovation.plan_aggregates import read_plan_aggregates
from src.renovation.plan_query_filters import (
    _SUMMARY_EXCLUDED_FIELDS,
    _column_filter_condition,
    _plan_order_by,
)
from src.renovation.renovation_id import (
    RENOVATION_ID_FORMULA_ENABLED,
    RenovationIdInput,
)
from src.renovation.schemas import (
    RenovationColumnFilter,  # noqa: TC001
    RenovationSortColumn,  # noqa: TC001
)
from src.renovation.service_common import (
    _ERR_PLAN_NOT_FOUND,
    _VIRTUAL_FIELDS,
    EXPORT_BATCH_SIZE,
    _reference_labels,
    _safe_renovation_id,
    defect_number_text,
)

from .errors import PlanExportRequiresJobError, RenovationPlanNotFoundError
from .plan_queries import _plan_by_state


@dataclass(slots=True)
class RenovationPlanExportMeta:
    """
    Plan metadata for the streaming XLSX writer — everything except the rows.

    `asset_ids` are the caller's permitted assets (already narrowed by the
    asset filter); `total` is the number of rows the row iterator will yield
    (the export-job progress denominator). The rows themselves are streamed in
    batches by `iter_plan_export_rows`, so a 300k-row plan never has to be
    materialized in one list.
    """

    plan_id: UUID
    baseline_generation: int
    state: RPlanState
    stamp: datetime
    reference_labels: dict[UUID, str]
    block: RBlock | None
    asset_ids: list[UUID]
    total: int
    # Additive numeric sums over the exported scope - the exported totals row
    # (the grid's pinned summary row). Keyed by the field's db name.
    totals: dict[str, float]


@dataclass(slots=True)
class RenovationPlanExportData:
    """
    Plan metadata and prepared rows for the streaming XLSX writer.

    Kept for the synchronous export endpoints and tests; the export-job worker
    uses `RenovationPlanExportMeta` + `iter_plan_export_rows` instead so memory
    stays bounded.
    """

    baseline_generation: int
    state: RPlanState
    stamp: datetime
    rows: list[tuple[int, str, str, dict[str, object]]]
    reference_labels: dict[UUID, str]
    # Responsibility block whose columns the export keeps (None — every column).
    block: RBlock | None = None
    # Additive numeric sums over the exported scope (the exported totals row).
    totals: dict[str, float] = dataclasses_field(default_factory=dict)
    # Default: write stored values instead of the plan's live formula columns.
    values_only: bool = True


def _export_columns() -> tuple[Column, ...]:
    """Return the stored `col_*` value columns, read directly (see `_plan_export_query`)."""
    columns: list[Column] = []
    for meta in field_metas():
        attribute = getattr(RenovationPlanRow, meta.db_name, None)
        if attribute is not None:
            columns.append(attribute)
    return tuple(columns)


# The plan's value columns, in table order. Read as plain columns: the previous
# `jsonb_strip_nulls(to_jsonb(row) - keys)` build measured ~2 ms/row on the
# 300k-row plan (the export's bottleneck, ~10 minutes), while the direct read
# is ~0.1 ms/row — the JSONB object with 215 keys is expensive to build,
# transfer and parse.
EXPORT_COLUMNS: tuple[Column, ...] = _export_columns()
EXPORT_COLUMN_NAMES: tuple[str, ...] = tuple(column.name for column in EXPORT_COLUMNS)


def _plan_export_scope(
    plan_id: UUID,
    asset_ids: list[UUID],
    *,
    filters: list[RenovationColumnFilter] | None = None,
    label_map: dict[UUID, str] | None = None,
    include_unassigned: bool = False,
) -> ColumnElement[bool]:
    """
    Build the WHERE scope of an export read (mirrors `_plan_row_condition`).

    `filters` and `sorting` are the same header state the grid sends to
    `POST /plan/rows/query`, so the «видимая таблица» export matches what the
    user sees; `include_unassigned` keeps the not-yet-assigned draft rows the
    grid also shows when no asset filter is active.
    """
    condition = col(RenovationPlanRow.plan_id) == plan_id
    asset_condition = col(RenovationPlanRow.asset_id).in_(asset_ids)
    if include_unassigned:
        asset_condition = asset_condition | (col(RenovationPlanRow.asset_id).is_(None) & literal(bool(asset_ids)))
    condition = condition & asset_condition
    for column_filter in filters or []:
        condition = condition & _column_filter_condition(column_filter, label_map or {})
    return condition


def _plan_export_query(
    plan_id: UUID,
    asset_ids: list[UUID],
    row_ids: list[UUID] | None,
    *,
    filters: list[RenovationColumnFilter] | None = None,
    sorting: list[RenovationSortColumn] | None = None,
    label_map: dict[UUID, str] | None = None,
    include_unassigned: bool = False,
) -> Select:
    """Build the export row query (direct value columns, scope, optional exact set)."""
    query = (
        sa_select(
            col(RenovationPlanRow.id),
            col(RenovationPlanRow.position),
            col(RAsset.name),
            col(RAsset.code),
            *EXPORT_COLUMNS,
        )
        .join(RAsset, col(RAsset.id) == col(RenovationPlanRow.asset_id))
        .where(
            _plan_export_scope(
                plan_id,
                asset_ids,
                filters=filters,
                label_map=label_map,
                include_unassigned=include_unassigned,
            )
        )
        .order_by(*_plan_order_by(sorting))
    )
    if row_ids is not None:
        query = query.where(col(RenovationPlanRow.id).in_(row_ids))
    return query


async def _resolve_export_plan(
    session: AsyncSession,
    plan_id: UUID | None,
    state: RPlanState,
) -> RenovationPlan:
    if plan_id is not None:
        plan = await session.get(RenovationPlan, plan_id)
        if plan is None:
            raise _ERR_PLAN_NOT_FOUND
        return plan
    plan = await _plan_by_state(session, state)
    if plan is None:
        message = f"Нет плана в состоянии «{state.value}»."
        raise RenovationPlanNotFoundError(message)
    return plan


async def _plan_export_totals(
    session: AsyncSession,
    plan: RenovationPlan,
    asset_ids: list[UUID],
    *,
    filters: list[RenovationColumnFilter] | None = None,
    label_map: dict[UUID, str] | None = None,
    include_unassigned: bool = False,
    row_ids: list[UUID] | None = None,
) -> dict[str, float]:
    """
    Sum the additive numeric fields over the exported scope.

    The exported totals row carries these numbers (the grid's pinned summary row
    shows the same).
    """
    numeric = [
        meta.db_name
        for meta in field_metas()
        if meta.cell_type == "number" and meta.db_name not in _SUMMARY_EXCLUDED_FIELDS
    ]
    columns = [func.coalesce(func.sum(getattr(RenovationPlanRow, name)), 0) for name in numeric]
    condition = _plan_export_scope(
        plan.id,
        asset_ids,
        filters=filters,
        label_map=label_map or {},
        include_unassigned=include_unassigned,
    )
    if row_ids is not None:
        condition = condition & col(RenovationPlanRow.id).in_(row_ids)
    # Built inline so session.exec can infer the SQLModel overload (a separately
    # bound sa_select(*columns) loses it - same as read_plan_summary).
    sums = (await session.exec(select(*columns).select_from(RenovationPlanRow).where(condition))).one()
    return {name: float(value or 0) for name, value in zip(numeric, sums, strict=True)}


async def read_plan_export_meta(
    session: AsyncSession,
    asset_ids: list[UUID],
    *,
    plan_id: UUID | None = None,
    state: RPlanState = RPlanState.WORKING,
    row_ids: list[UUID] | None = None,
    block: RBlock | None = None,
    filters: list[RenovationColumnFilter] | None = None,
    sorting: list[RenovationSortColumn] | None = None,
    include_unassigned: bool = False,
) -> RenovationPlanExportMeta:
    """
    Resolve the export scope without reading rows.

    Plan, stamp, row count, reference labels and the responsibility block. The
    count honours the same header filters as the row read, so the job's progress
    total matches what the export actually writes.
    """
    plan = await _resolve_export_plan(session, plan_id, state)
    # Validate the client-provided sort columns even when the count query does
    # not otherwise touch the ordered row projection.
    _plan_order_by(sorting)
    label_map = await _reference_labels(session)
    count_query = (
        sa_select(func.count())
        .select_from(RenovationPlanRow)
        .where(
            _plan_export_scope(
                plan.id,
                asset_ids,
                filters=filters,
                label_map=label_map,
                include_unassigned=include_unassigned,
            )
        )
    )
    if row_ids is not None:
        count_query = count_query.where(col(RenovationPlanRow.id).in_(row_ids))
    # ty cannot match this aggregate to the sqlmodel `exec` overloads: the
    # `select()` it returns carries no row type once the query is an aggregate,
    # so the call is typed by hand here rather than silenced for a real error.
    total = int((await session.exec(count_query)).one()[0])  # ty: ignore[no-matching-overload]
    totals = await _plan_export_totals(
        session,
        plan,
        asset_ids,
        filters=filters,
        label_map=label_map,
        include_unassigned=include_unassigned,
        row_ids=row_ids,
    )
    return RenovationPlanExportMeta(
        plan_id=plan.id,
        baseline_generation=plan.baseline_generation,
        state=plan.state,
        stamp=await _plan_export_stamp(session, plan, asset_ids),
        reference_labels=label_map,
        block=block,
        asset_ids=list(asset_ids),
        total=total,
        totals=totals,
    )


async def iter_plan_export_rows(
    session: AsyncSession,
    *,
    plan_id: UUID,
    asset_ids: list[UUID],
    row_ids: list[UUID] | None = None,
    filters: list[RenovationColumnFilter] | None = None,
    sorting: list[RenovationSortColumn] | None = None,
    include_unassigned: bool = False,
    batch_size: int = EXPORT_BATCH_SIZE,
) -> AsyncIterator[list[tuple[int, str, str, dict[str, object]]]]:
    """
    Stream prepared export rows in batches.

    Each row is `(position, asset name, repair code, values)`. The values are
    the stored `col_*` columns (NULLs dropped — the sparse shape the writers
    expect). Formula fields are recomputed ONLY for rows that miss a calculated
    value (recalc happens on edit; adopted/imported rows may never have run it),
    so a normal plan skips the engine entirely — it used to cost ~2 minutes for
    300k rows. A server-side cursor keeps memory bounded: one batch at a time.
    """
    label_map = await _reference_labels(session)
    engine = formula_engine()
    calculated_fields = tuple(
        meta.db_name for meta in field_metas() if meta.is_calculated and meta.db_name not in _VIRTUAL_FIELDS
    )

    def _prepare(values: dict[str, object], repair_code: str) -> dict[str, object]:
        if any(values.get(field) is None for field in calculated_fields):
            engine.materialize(values)
        if RENOVATION_ID_FORMULA_ENABLED and not values.get("work_or_repair_code"):
            values["work_or_repair_code"] = _sparse_row_renovation_id(values, repair_code, label_map)
        return values

    def _prepare_entry(entry: object) -> tuple[int, str, str, dict[str, object]]:
        row = cast("Sequence[object]", entry)
        position = cast("int", row[1])
        asset_name = cast("str", row[2])
        repair_code = cast("str", row[3])
        values: dict[str, object] = {
            name: value for name, value in zip(EXPORT_COLUMN_NAMES, row[4:], strict=True) if value is not None
        }
        prepared = _prepare(values, repair_code)
        # Materialization drops every calculated field; re-add the synthetic
        # column afterwards so it survives into the workbook.
        prepared[ROW_TYPE_FIELD] = "Обычная"
        prepared[CHILD_COUNT_FIELD] = 0
        return (position, asset_name, repair_code, prepared)

    def _prepare_partition(
        partition: Sequence[object],
    ) -> list[tuple[int, str, str, dict[str, object]]]:
        return [_prepare_entry(entry) for entry in partition]

    if row_ids is not None:
        # Exact-set exports can be large too. Query only one requested ID batch,
        # retaining the caller's order without materializing the whole plan.
        for start in range(0, len(row_ids), batch_size):
            ids = row_ids[start : start + batch_size]
            batch_query = _plan_export_query(
                plan_id,
                asset_ids,
                ids,
                filters=filters,
                sorting=sorting,
                include_unassigned=include_unassigned,
            )
            entries = (await session.exec(batch_query)).all()  # ty: ignore[no-matching-overload]
            prepared = await asyncio.to_thread(_prepare_partition, entries)
            by_id = {entry[0]: value for entry, value in zip(entries, prepared, strict=True)}
            yield [by_id[row_id] for row_id in ids if row_id in by_id]
        return
    # Virtual aggregate rows lead a whole-plan workbook, one per group. An
    # exact-set export keeps only the requested records, in the caller's order.
    assets = (await session.exec(select(RAsset).where(col(RAsset.id).in_(asset_ids)))).all()
    aggregates = await read_plan_aggregates(session, list(assets), plan_id=plan_id)
    if aggregates:
        yield [(0, str(item.values.get("col_002", "")), "", dict(item.values)) for item in aggregates]
    query = _plan_export_query(
        plan_id,
        asset_ids,
        None,
        filters=filters,
        sorting=sorting,
        include_unassigned=include_unassigned,
    )
    result = await session.stream(query)
    try:
        async for partition in result.partitions(batch_size):
            # Formula materialization is CPU-bound: run it off the event loop
            # so the API stays responsive while a plan export is generating.
            yield await asyncio.to_thread(_prepare_partition, partition)
    finally:
        await result.close()


async def read_plan_export_data(
    session: AsyncSession,
    assets: list[RAsset],
    *,
    plan_id: UUID | None = None,
    state: RPlanState = RPlanState.WORKING,
    row_ids: list[UUID] | None = None,
    asset_name: str | None = None,
    block: RBlock | None = None,
    filters: list[RenovationColumnFilter] | None = None,
    sorting: list[RenovationSortColumn] | None = None,
    values_only: bool = True,
) -> RenovationPlanExportData:
    """
    Read plan rows directly for XLSX export without a 94k-row Pydantic copy.

    `asset_name` narrows the rows to one asset; `block` narrows the exported
    columns to one responsibility block; `filters` are the grid's header filters
    (the server-side "visible" scope). Synchronous path (the old streaming
    endpoints/tests); export jobs stream through `read_plan_export_meta` +
    `iter_plan_export_rows`.
    """
    asset_ids = [asset.id for asset in assets]
    if asset_name is not None:
        asset_ids = [asset.id for asset in assets if asset.name == asset_name]
    include_unassigned = asset_name is None
    meta = await read_plan_export_meta(
        session,
        asset_ids,
        plan_id=plan_id,
        state=state,
        row_ids=row_ids,
        block=block,
        filters=filters,
        sorting=sorting,
        include_unassigned=include_unassigned,
    )
    rows: list[tuple[int, str, str, dict[str, object]]] = []
    if meta.total > INLINE_EXPORT_MAX_ROWS:
        raise PlanExportRequiresJobError
    async for batch in iter_plan_export_rows(
        session,
        plan_id=meta.plan_id,
        asset_ids=asset_ids,
        row_ids=row_ids,
        filters=filters,
        sorting=sorting,
        include_unassigned=include_unassigned,
    ):
        # READ COMMITTED can see inserts after the count. Never keep reading
        # an unexpectedly growing plan into the HTTP process.
        if len(rows) + len(batch) > INLINE_EXPORT_MAX_ROWS:
            raise PlanExportRequiresJobError
        rows.extend(batch)
    return RenovationPlanExportData(
        baseline_generation=meta.baseline_generation,
        state=meta.state,
        stamp=meta.stamp,
        rows=rows,
        reference_labels=meta.reference_labels,
        block=meta.block,
        totals=meta.totals,
        values_only=values_only,
    )


async def _plan_export_stamp(
    session: AsyncSession,
    plan: RenovationPlan,
    asset_ids: list[UUID],
) -> datetime:
    """
    Timestamp for the exported plan file name.

    A working plan carries no frozen archive timestamp, so its name should read
    the moment of the table's last edit: the max row.updated_at within the
    caller's asset scope (falling back to the plan stamp when a row was never
    touched). Pending/archived plans were frozen when submitted/approved, so
    their own updated_at is that moment.
    """
    if plan.state != RPlanState.WORKING:
        return plan.updated_at
    latest = (
        await session.exec(  # ty: ignore[no-matching-overload]
            sa_select(func.max(col(RenovationPlanRow.updated_at))).where(
                col(RenovationPlanRow.plan_id) == plan.id,
                col(RenovationPlanRow.asset_id).in_(asset_ids),
            )
        )
    ).one_or_none()
    return latest[0] if latest else plan.updated_at


def _sparse_row_renovation_id(
    values: dict[str, object],
    asset_repair_code: str,
    label_map: dict[UUID, str],
) -> str | None:
    """Compute a missing renovation ID from a sparse export row."""
    work_category_id = values.get("work_category_id")
    work_type_id = values.get("work_type_id")
    defect = values.get("defect_list_or_bill_of_quantities_number")
    project_code = values.get("plan_adjustment_type")
    result = _safe_renovation_id(
        RenovationIdInput(
            existing_id=None,
            start_date=str(values.get("work_start_date") or "") or None,
            asset_repair_code=asset_repair_code,
            direction_code=str(values.get("lotting_activity_direction_code") or "") or None,
            bpof_section=str(values.get("bpof_section") or "") or None,
            work_category=label_map.get(UUID(str(work_category_id))) if work_category_id else None,
            project_code=str(project_code) if project_code else None,
            defect_number=defect_number_text(defect),
            technology_position=str(values.get("process_position") or "") or None,
            work_type_label=label_map.get(UUID(str(work_type_id))) if work_type_id else None,
        )
    )
    return result.value
