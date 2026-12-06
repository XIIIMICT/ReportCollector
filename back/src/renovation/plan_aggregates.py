"""
Virtual aggregate rows of the renovation plan.

The plan is grouped by three form columns (10 «Технологическая позиция»,
11 «Инвентарный номер», 16 «ID категории работ»). One aggregate row per group is
computed over the WHOLE plan with a single GROUP BY and returned separately from
the paged detail window: the chunked reader and its keyset pagination stay
untouched, and the aggregates do not depend on header filters or sorting.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import String, func
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.renovation.form_schema import RenovationFieldMeta, field_metas
from src.renovation.models import RAsset
from src.renovation.plan import RenovationPlan, RenovationPlanRow, RPlanState
from src.renovation.plan_queries import _plan_by_state
from src.renovation.schemas import RenovationAggregateRowRead
from src.renovation.service_common import _reference_labels, plan_row_group_key

# Grouping columns (form positions 10, 11 and 16).
_GROUP_FIELDS = ("process_position", "inventory_number", "work_category_id")
# Free-text and identity fields are intentionally not aggregated.
_SKIP_FIELDS = frozenset({"note", "work_or_repair_code"})
# The virtual «Предприятие» column is an asset FK without a row column.
_ASSET_FIELD = "col_002"
_START_DATE = "work_start_date"
_END_DATE = "work_end_date"
# Duration is derived from the aggregate's own min/max dates, not summed.
_DURATION_FIELD = "work_duration_days"


async def _plan_for_aggregates(
    session: AsyncSession,
    plan_id: UUID | None,
    state: RPlanState,
) -> RenovationPlan | None:
    if plan_id is not None:
        return await session.get(RenovationPlan, plan_id)
    return await _plan_by_state(session, state)


def _plan_asset_condition(plan: RenovationPlan, asset_ids: list[Any]) -> Any:  # noqa: ANN401
    return (col(RenovationPlanRow.plan_id) == plan.id) & (
        col(RenovationPlanRow.asset_id).in_(asset_ids)
        | (col(RenovationPlanRow.asset_id).is_(None) & (len(asset_ids) > 0))
    )


async def count_plan_aggregate_groups(
    session: AsyncSession,
    assets: list[RAsset],
    *,
    plan_id: UUID | None = None,
    state: RPlanState = RPlanState.WORKING,
) -> int:
    """Count virtual groups without evaluating ~200 aggregate expressions."""
    plan = await _plan_for_aggregates(session, plan_id, state)
    if plan is None:
        return 0
    grouped = (
        select(1)
        .select_from(RenovationPlanRow)
        .where(_plan_asset_condition(plan, [asset.id for asset in assets]))
        .group_by(*[getattr(RenovationPlanRow, name) for name in _GROUP_FIELDS])
        .subquery()
    )
    return int((await session.exec(select(func.count()).select_from(grouped))).one())


async def read_plan_aggregates(
    session: AsyncSession,
    assets: list[RAsset],
    *,
    plan_id: UUID | None = None,
    state: RPlanState = RPlanState.WORKING,
) -> list[RenovationAggregateRowRead]:
    """One row per (position 10, 11, 16) group over the whole plan version."""
    plan = await _plan_for_aggregates(session, plan_id, state)
    if plan is None:
        return []
    label_map = await _reference_labels(session)
    asset_ids = [asset.id for asset in assets]

    group_columns = [getattr(RenovationPlanRow, name) for name in _GROUP_FIELDS]

    # DISTINCT values joined by comma is the «select distinct» contract. Use
    # array_agg(DISTINCT x ORDER BY x) rather than string_agg: PostgreSQL gives
    # string_agg no order guarantee, so comma-joined labels could change between
    # identical requests. Cast to text so UUID, numeric and text columns all
    # produce one string expression.
    def ordered_distinct(expression: Any) -> Any:  # noqa: ANN401
        return func.array_agg(aggregate_order_by(func.distinct(expression), expression))

    aggregates = []
    field_by_key: dict[str, RenovationFieldMeta] = {}
    for meta in field_metas():
        if meta.db_name in _SKIP_FIELDS:
            continue
        if meta.db_name in ("__row_type", _DURATION_FIELD):
            continue
        if meta.db_name == _ASSET_FIELD:
            asset_name = func.coalesce(RAsset.name, "")
            expression = ordered_distinct(asset_name)
        elif meta.cell_type == "number":
            expression = func.sum(getattr(RenovationPlanRow, meta.db_name))
        elif meta.db_name == _START_DATE:
            expression = func.min(getattr(RenovationPlanRow, meta.db_name))
        elif meta.db_name == _END_DATE:
            expression = func.max(getattr(RenovationPlanRow, meta.db_name))
        else:
            expression = ordered_distinct(func.cast(getattr(RenovationPlanRow, meta.db_name), String))
        aggregates.append(expression.label(meta.db_name))
        field_by_key[meta.db_name] = meta

    query = (
        select(*group_columns, func.count().label("group_count"), *aggregates)
        .outerjoin(RAsset, col(RAsset.id) == col(RenovationPlanRow.asset_id))
        .where(_plan_asset_condition(plan, asset_ids))
        .group_by(*group_columns)
        .order_by(*group_columns)
    )

    def joined_from_array(raw: object) -> str | None:
        if not isinstance(raw, (list, tuple)):
            return None
        parts = sorted({str(part) for part in raw if part is not None and str(part) != ""})
        return ",".join(parts) if parts else None

    rows = (await session.exec(query)).all()
    result: list[RenovationAggregateRowRead] = []
    for row in rows:
        values: dict[str, str | float | bool] = {"__row_type": "Агрегирующая"}
        for db_name, meta in field_by_key.items():
            raw = getattr(row, db_name, None)
            if raw is None:
                continue
            if db_name == _ASSET_FIELD or meta.cell_type in {"text", "boolean", "date"}:
                # Text/boolean and non-span date fields aggregate with
                # array_agg(DISTINCT …), which returns a LIST. A bare str()
                # would leak "[None]" / "['2026-12-02']" into the wire value
                # and break date parsers on export. The span dates still use
                # min/max and arrive as scalars, so keep those as-is.
                joined = joined_from_array(raw)
                if joined is not None:
                    values[db_name] = joined
                elif not isinstance(raw, (list, tuple)):
                    values[db_name] = str(raw)
            elif meta.cell_type == "reference":
                # Store distinct LABELS, not the UUIDs, exactly like a detail row.
                parts = raw if isinstance(raw, (list, tuple)) else [raw]
                labels = {label_map.get(UUID(str(part))) for part in parts if part}
                labels.discard(None)
                if labels:
                    values[db_name] = ",".join(sorted(str(label) for label in labels))
            elif meta.cell_type == "number":
                values[db_name] = float(raw)
            else:
                values[db_name] = str(raw)
        # «Продолжительность, дни» of the aggregate is its own date span:
        # max(end) − min(start), never the sum of the detail durations.
        if row.work_start_date is not None and row.work_end_date is not None:
            values[_DURATION_FIELD] = float((row.work_end_date - row.work_start_date).days)
        key_values = [getattr(row, name, None) for name in _GROUP_FIELDS]
        result.append(
            RenovationAggregateRowRead(
                id=f"aggregate:{plan_row_group_key(*[str(value) if value is not None else None for value in key_values])}",
                groupKey=plan_row_group_key(*[str(value) if value is not None else None for value in key_values]),
                count=int(row.group_count),
                values=values,
            )
        )
    return result
