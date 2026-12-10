"""
Remote-tree reads for the renovation plan.

RevoGrid Pro's `tree.remote` asks for ROOTS and CHILDREN separately. Roots are
the virtual aggregate groups; children are that group's detail rows. Loading a
group's children as one branch is what makes the group atomic: the grid can no
longer show an aggregate together with only part of its details at a chunk
boundary (the old InfinityScroll + manual-tree arrangement could).

Both branches share the plan's visible-asset, header-filter and sort scope. A
group exists while at least one of its details matches; its children are
exactly the matching details. Aggregate VALUES stay whole-plan, as they were
before the tree migration.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import func
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.renovation.models import RAsset
from src.renovation.plan import RenovationPlanRow, RPlanState
from src.renovation.plan_aggregates import (
    _GROUP_FIELDS,
    _group_key_condition,
    _plan_for_aggregates,
    read_plan_aggregates,
)
from src.renovation.plan_query_filters import (
    _child_count_sort_direction,
    _plan_order_by,
    _plan_row_condition,
)
from src.renovation.schemas import (
    RenovationAggregateRowRead,
    RenovationColumnFilter,
    RenovationPlanRowRead,
    RenovationSortColumn,
    RenovationTreeLocationRead,
)
from src.renovation.service_common import (
    _plan_row_read,
    _reference_labels,
    plan_row_group_key,
)


def _group_key_from_row(row: object) -> str:
    return plan_row_group_key(
        *[str(value) if value is not None else None for value in (getattr(row, name, None) for name in _GROUP_FIELDS)]
    )


async def read_tree_roots(
    session: AsyncSession,
    assets: list[RAsset],
    *,
    plan_id: UUID | None = None,
    state: RPlanState = RPlanState.WORKING,
    offset: int = 0,
    limit: int = 100,
    asset_name: str | None = None,
    filters: list[RenovationColumnFilter] | None = None,
    sorting: list[RenovationSortColumn] | None = None,
    time_zone: str | None = None,
) -> tuple[list[RenovationAggregateRowRead], int]:
    """One page of groups that have a matching detail, plus the group count."""
    plan = await _plan_for_aggregates(session, plan_id, state)
    if plan is None:
        return [], 0
    label_map = await _reference_labels(session)
    condition = _plan_row_condition(
        plan,
        assets,
        asset_name=asset_name,
        filters=filters,
        label_map=label_map,
        position_from=None,
        position_to=None,
        time_zone=time_zone,
    )
    group_columns = [getattr(RenovationPlanRow, name) for name in _GROUP_FIELDS]
    groups = (
        select(*group_columns, func.count().label("group_count")).where(condition).group_by(*group_columns).subquery()
    )
    total = int((await session.exec(select(func.count()).select_from(groups))).one())
    ordered = [col(groups.c[name]) for name in _GROUP_FIELDS]
    # The default plan sorting is by DIRECT-child count ascending. It orders
    # roots here; details keep their position order (`_plan_order_by` ignores
    # the virtual level). Keeping the group columns as a tie-break makes the
    # pages deterministic and `locate` able to reproduce the same root index.
    count_order = _child_count_sort_direction(sorting)
    root_order: list[Any] = [col(groups.c["group_count"])]
    if count_order == "asc":
        root_order[0] = col(groups.c["group_count"]).asc()
    elif count_order == "desc":
        root_order[0] = col(groups.c["group_count"]).desc()
    else:
        root_order = []
    page = (await session.exec(select(*ordered).order_by(*root_order, *ordered).offset(offset).limit(limit))).all()
    keys = [_group_key_from_row(row) for row in page]
    aggregates = await read_plan_aggregates(session, assets, plan_id=plan.id, state=state, keys=keys)
    by_key = {item.groupKey: item for item in aggregates}
    return [by_key[key] for key in keys if key in by_key], total


async def read_tree_children(
    session: AsyncSession,
    assets: list[RAsset],
    *,
    group_key: str,
    plan_id: UUID | None = None,
    state: RPlanState = RPlanState.WORKING,
    offset: int = 0,
    limit: int = 100,
    asset_name: str | None = None,
    filters: list[RenovationColumnFilter] | None = None,
    sorting: list[RenovationSortColumn] | None = None,
    time_zone: str | None = None,
) -> tuple[list[RenovationPlanRowRead], int]:
    """One page of a group's matching detail rows, plus their total."""
    plan = await _plan_for_aggregates(session, plan_id, state)
    if plan is None:
        return [], 0
    label_map = await _reference_labels(session)
    condition = _plan_row_condition(
        plan,
        assets,
        asset_name=asset_name,
        filters=filters,
        label_map=label_map,
        position_from=None,
        position_to=None,
        time_zone=time_zone,
    ) & _group_key_condition([group_key])
    total = int((await session.exec(select(func.count()).where(condition))).one())
    rows = (
        await session.exec(
            select(RenovationPlanRow, RAsset)
            .outerjoin(RAsset, col(RAsset.id) == col(RenovationPlanRow.asset_id))
            .where(condition)
            .order_by(*_plan_order_by(sorting))
            .offset(offset)
            .limit(limit)
        )
    ).all()
    return [_plan_row_read(row, asset, label_map) for row, asset in rows], total


async def locate_tree_position(
    session: AsyncSession,
    assets: list[RAsset],
    *,
    position: int,
    plan_id: UUID | None = None,
    state: RPlanState = RPlanState.WORKING,
    asset_name: str | None = None,
    filters: list[RenovationColumnFilter] | None = None,
    sorting: list[RenovationSortColumn] | None = None,
    time_zone: str | None = None,
) -> RenovationTreeLocationRead | None:
    """
    Resolve a plan row number onto the fully expanded tree's source indices.

    Used by the structural tail jump and the remembered-position restore: the
    grid's `scrollToRow` needs a SOURCE index, not a plan «№», once aggregates
    and their details interleave. Returns None for an empty scope.
    """
    plan = await _plan_for_aggregates(session, plan_id, state)
    if plan is None:
        return None
    label_map = await _reference_labels(session)
    condition = _plan_row_condition(
        plan,
        assets,
        asset_name=asset_name,
        filters=filters,
        label_map=label_map,
        position_from=None,
        position_to=None,
        time_zone=time_zone,
    )
    total = int((await session.exec(select(func.count()).where(condition))).one())
    if total == 0:
        return None
    earlier = int(
        (await session.exec(select(func.count()).where(condition & (col(RenovationPlanRow.position) < position)))).one()
    )
    detail_offset = min(earlier, total - 1)
    target = (
        await session.exec(
            select(RenovationPlanRow)
            .where(condition)
            .order_by(col(RenovationPlanRow.position), col(RenovationPlanRow.id))
            .offset(detail_offset)
            .limit(1)
        )
    ).one_or_none()
    if target is None:
        return None
    group_key = plan_row_group_key(
        *[str(getattr(target, name)) if getattr(target, name) is not None else None for name in _GROUP_FIELDS]
    )
    group_columns = [getattr(RenovationPlanRow, name) for name in _GROUP_FIELDS]
    groups = (
        select(*group_columns, func.count().label("group_count")).where(condition).group_by(*group_columns).subquery()
    )
    ordered = [col(groups.c[name]) for name in _GROUP_FIELDS]
    count_order = _child_count_sort_direction(sorting)
    root_order: list[Any] = [col(groups.c["group_count"])]
    if count_order == "asc":
        root_order[0] = col(groups.c["group_count"]).asc()
    elif count_order == "desc":
        root_order[0] = col(groups.c["group_count"]).desc()
    else:
        root_order = []
    group_rows = (await session.exec(select(*ordered).order_by(*root_order, *ordered))).all()
    keys = [_group_key_from_row(row) for row in group_rows]
    root_index = keys.index(group_key) if group_key in keys else 0
    child_ids = (
        await session.exec(
            select(col(RenovationPlanRow.id))
            .where(condition & _group_key_condition([group_key]))
            .order_by(*_plan_order_by(sorting))
        )
    ).all()
    ids = [str(value) for value in child_ids]
    child_index = ids.index(str(target.id)) if str(target.id) in ids else 0
    return RenovationTreeLocationRead(
        rootIndex=root_index,
        childIndex=child_index,
        groupKey=group_key,
        sourceIndex=root_index + 1 + child_index,
    )
