"""
Renovation plan READ surface: access resolution, meta, plan rows, facets, summary, versions, diff and the streaming export queries.

Moved verbatim from ``service.py`` (Phase 4). ``service.py`` re-exports these
names so existing importers keep working. Import/export orchestration and
cell mutations live in other modules; this one performs no writes.
"""

from uuid import UUID

from sqlalchemy import func, literal
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.auth.models import Project, User
from src.auth.service import (
    CurrentUserIdentity,
    get_user_by_identity,
)
from src.common.export import INLINE_EXPORT_MAX_ROWS
from src.renovation.constants import RENOVATION_PROJECT_KEY
from src.renovation.form_schema import (
    RenovationFieldMeta,
    RenovationHeaderCell,
    catalog_labels,
    field_metas,
    header_rows,
)
from src.renovation.models import RAsset, RBlock, RProjectRole, RUserAsset, RUserRole
from src.renovation.plan import (
    RenovationPlan,
    RenovationPlanRow,
    RenovationReferenceValue,
    RPlanState,
)
from src.renovation.schemas import (
    RenovationAssetRead,
    RenovationCatalogOptionRead,
    RenovationCatalogRead,
    RenovationColumnFilter,
    RenovationDiffCellRead,
    RenovationDiffRead,
    RenovationDiffRowRead,
    RenovationFieldRead,
    RenovationHeaderCellRead,
    RenovationHeaderRowRead,
    RenovationMetaRead,
    RenovationPlanRead,
    RenovationPlanRowsRead,
    RenovationPlanVersionRead,
    RenovationSortColumn,
)
from src.renovation.service_common import (
    _ERR_DIFF_ARCHIVED_ONLY,
    _ERR_PLAN_NOT_FOUND,
    _VIRTUAL_FIELDS,
    NoRenovationAccessError,
    _baseline_boundary,
    _plan_row_read,
    _previous_archived_plan,
    _reference_labels,
    _row_renovation_id,
    _row_value_label,
    _rows_by_position,
)

from .errors import RenovationPlanNotFoundError
from .plan_queries import _plan_by_state, _plan_id_by_state, _renovation_project_id


async def resolve_renovation_access(
    session: AsyncSession,
    identity: CurrentUserIdentity,
) -> tuple[User, list[RProjectRole], list[RAsset], RBlock | None]:
    """
    Return (user, roles, available assets, responsibility block).

    Admin, approver and block owners (Техническая дирекция/Дирекция КСиР/Дирекция МТО) always see
    all assets (a block owner is responsible for a whole block, not a subset of
    assets); only an asset worker is limited to the assets assigned in
    r_user_assets. The block comes from the user's r_user_roles link (empty for
    central roles). Raises NoRenovationAccessError if the user has no active
    role in the project.
    """
    user = await get_user_by_identity(session, identity)
    if user is None or user.is_deleted:
        raise NoRenovationAccessError

    links = (
        await session.exec(
            select(RUserRole)
            .join(Project, col(Project.id) == col(RUserRole.project_id))
            .where(
                col(RUserRole.user_id) == user.id,
                col(Project.key) == RENOVATION_PROJECT_KEY,
                col(RUserRole.is_active).is_(True),
            )
            .order_by(col(RUserRole.role))
        )
    ).all()
    if not links:
        raise NoRenovationAccessError
    roles = [link.role for link in links]
    block = links[0].block

    if any(role in (RProjectRole.ADMIN, RProjectRole.APPROVER, RProjectRole.BLOCK_OWNER) for role in roles):
        assets = (await session.exec(select(RAsset).order_by(RAsset.name))).all()
    else:
        assets = (
            await session.exec(
                select(RAsset)
                .join(RUserAsset, col(RUserAsset.asset_id) == col(RAsset.id))
                .where(RUserAsset.user_id == user.id)
                .order_by(RAsset.name)
            )
        ).all()
        if not assets:
            # An asset worker without a single grant is EQUIVALENT to blocked:
            # nothing is visible, so the project is denied rather than opened
            # empty.
            raise NoRenovationAccessError
    return user, roles, list(assets), block


async def read_meta(
    session: AsyncSession,
    assets: list[RAsset],
    *,
    user_block: RBlock | None = None,
    user_roles: list[RProjectRole] | None = None,
) -> RenovationMetaRead:
    """Form dictionaries: assets, reference catalogs, field descriptions."""
    options = (
        await session.exec(
            select(RenovationReferenceValue).order_by(
                col(RenovationReferenceValue.catalog),
                col(RenovationReferenceValue.label),
            )
        )
    ).all()
    by_catalog: dict[str, list[RenovationReferenceValue]] = {}
    for option in options:
        by_catalog.setdefault(option.catalog.value, []).append(option)
    catalogs: list[RenovationCatalogRead] = []
    for catalog_id, values in by_catalog.items():
        catalogs.append(
            RenovationCatalogRead(
                id=catalog_id,
                label=catalog_labels().get(catalog_id, catalog_id),
                options=[RenovationCatalogOptionRead(valueId=str(value.id), label=value.label) for value in values],
            )
        )
    working_id = await _plan_id_by_state(session, RPlanState.WORKING)
    pending_id = await _plan_id_by_state(session, RPlanState.PENDING_APPROVAL)
    return RenovationMetaRead(
        assets=[_asset_read(asset) for asset in assets],
        catalogs=catalogs,
        fields=[_field_read(meta) for meta in field_metas()],
        headerCells=[_header_cell_read(cell) for _, cells in header_rows() for cell in cells],
        headerRows=[_header_row_read(level, cells) for level, cells in header_rows()],
        workingPlanId=working_id,
        pendingPlanId=pending_id,
        userBlock=user_block.value if user_block is not None else None,
        userRoles=sorted({role.value for role in user_roles}) if user_roles else [],
    )


def _asset_read(asset: RAsset) -> RenovationAssetRead:
    return RenovationAssetRead(
        id=asset.id,
        code=asset.code,
        repairCode=asset.code,
        name=asset.name,
    )


def _field_read(meta: RenovationFieldMeta) -> RenovationFieldRead:
    return RenovationFieldRead(
        dbName=meta.db_name,
        label=meta.label,
        cellType=meta.cell_type,
        catalog=meta.catalog,
        isCalculated=meta.is_calculated,
        isReadOnly=meta.is_read_only,
        decimals=meta.decimals,
        position=meta.position,
        ordinal=meta.ordinal,
        responsibilityBlock=meta.responsibility_block,
        rules=[dict(rule) for rule in meta.rules],
        allowNull=meta.allow_null,
    )


def _header_row_read(level: int, cells: tuple[RenovationHeaderCell, ...]) -> RenovationHeaderRowRead:
    return RenovationHeaderRowRead(
        level=level,
        cells=[_header_cell_read(cell) for cell in cells],
    )


def _header_cell_read(cell: RenovationHeaderCell) -> RenovationHeaderCellRead:
    return RenovationHeaderCellRead(
        id=cell.cell_id,
        text=cell.text,
        startPosition=cell.start_position,
        colSpan=cell.col_span,
        rowSpan=cell.row_span,
        level=cell.level,
        excelRange=cell.excel_range,
    )


# Compatibility budget for the legacy full-plan read (`GET /plan`). It
# deliberately matches the owner-approved inline-work row budget
# (`INLINE_EXPORT_MAX_ROWS`): one row becomes a Pydantic model with ~215 values,
# so an unbounded read of the 261k-row live plan would materialize tens of
# millions of Python objects inside the request process. This is a resource
# guard, NOT a product value-count cap. Above the bound the endpoint returns a
# stable, actionable error and directs the client to paged reads; it never
# returns a truncated plan.
FULL_PLAN_READ_MAX_ROWS = INLINE_EXPORT_MAX_ROWS


class PlanFullReadTooLargeError(RuntimeError):
    """
    The full-plan read scope exceeds `FULL_PLAN_READ_MAX_ROWS`.

    Unlike the export path, there is no job fallback for a full JSON plan
    response: the legacy contract is kept only for small plans. `limit` is the
    bound the caller exceeded; no rows are materialized or returned.
    """

    def __init__(self, limit: int) -> None:
        super().__init__(f"Full plan read exceeds the {limit}-row compatibility budget")
        self.limit = limit


async def read_plan(
    session: AsyncSession,
    assets: list[RAsset],
    *,
    plan_id: UUID | None = None,
    state: RPlanState = RPlanState.WORKING,
) -> RenovationPlanRead:
    """
    Return a plan version with rows (reference fields as labels, renovation ID).

    Bounded by `FULL_PLAN_READ_MAX_ROWS`: the query fetches one row beyond the
    budget and refuses the whole request if it arrives. The extra row is the
    overflow signal — the plan is never truncated and never fully materialized.
    """
    if plan_id is not None:
        plan = await session.get(RenovationPlan, plan_id)
        if plan is None:
            raise _ERR_PLAN_NOT_FOUND
    else:
        plan = await _plan_by_state(session, state)
        if plan is None:
            error = RenovationPlanNotFoundError(f"Нет плана в состоянии «{state.value}».")
            raise error
    asset_ids = [asset.id for asset in assets]
    label_map = await _reference_labels(session)
    rows = (
        await session.exec(
            select(RenovationPlanRow, RAsset)
            .outerjoin(RAsset, col(RAsset.id) == col(RenovationPlanRow.asset_id))
            .where(col(RenovationPlanRow.plan_id) == plan.id)
            .where(
                col(RenovationPlanRow.asset_id).in_(asset_ids)
                | (col(RenovationPlanRow.asset_id).is_(None) & literal(bool(asset_ids)))
            )
            .order_by(col(RenovationPlanRow.position))
            # Fetch one extra row: it proves the scope is larger than the budget
            # without ever pulling the whole plan into this process.
            .limit(FULL_PLAN_READ_MAX_ROWS + 1)
        )
    ).all()
    if len(rows) > FULL_PLAN_READ_MAX_ROWS:
        raise PlanFullReadTooLargeError(FULL_PLAN_READ_MAX_ROWS)
    baseline_boundary = await _baseline_boundary(session) if plan.state == RPlanState.WORKING else None
    return RenovationPlanRead(
        id=plan.id,
        state=plan.state.value,
        baselineGeneration=plan.baseline_generation,
        updatedAt=plan.updated_at,
        updatedBy=plan.updated_by,
        rows=[_plan_row_read(row, asset, label_map) for row, asset in rows],
        baselineBoundary=baseline_boundary,
    )


# Façade: the extracted sibling modules own the implementations, while every
# historical `from src.renovation.plan_reads import X` keeps resolving here.
from src.renovation.plan_export_reads import (  # noqa: F401
    RenovationPlanExportData,
    RenovationPlanExportMeta,
    iter_plan_export_rows,
    read_plan_export_data,
    read_plan_export_meta,
)
from src.renovation.plan_facets import read_plan_facets  # noqa: F401
from src.renovation.plan_query_filters import (  # noqa: F401
    _SUMMARY_EXCLUDED_FIELDS,
    _count_plan_scope,
    _empty_plan_window,
    _plan_id_issues,
    _plan_order_by,
    _plan_row_condition,
    _submit_id_validation_error,
    _window_anchor_position,
)


async def read_plan_rows(
    session: AsyncSession,
    assets: list[RAsset],
    *,
    plan_id: UUID | None = None,
    state: RPlanState = RPlanState.WORKING,
    offset: int = 0,
    limit: int = 1000,
    asset_name: str | None = None,
    filters: list[RenovationColumnFilter] | None = None,
    sorting: list[RenovationSortColumn] | None = None,
    position_from: int | None = None,
    position_to: int | None = None,
    anchor_position: int | None = None,
    time_zone: str | None = None,
) -> RenovationPlanRowsRead:
    """
    Return a window of plan rows plus the total row count (lazy loading).

    `anchor_position` additionally resolves a stored row position onto the
    current filtered scope: the response's `anchorOffset` is the number of
    matching rows BEFORE that position, so the client can keep the same row
    centred after a reload or a filter change (0 when every row is after it,
    `total` when the anchor is past the last row).
    """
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

    # Show the caller's asset rows plus the not-yet-assigned empty drafts; the
    # header and row-number filters combine with AND, so offset/limit count only
    # the matching rows.
    row_condition = _plan_row_condition(
        plan,
        assets,
        time_zone=time_zone,
        asset_name=asset_name,
        filters=filters,
        label_map=label_map,
        position_from=position_from,
        position_to=position_to,
    )
    # The filtered total (the rows matching every filter) and the whole-plan
    # total (the «всего» counter, which never shrinks when a filter hides rows)
    # come from a single round-trip via conditional aggregation. The plan total
    # is ALWAYS returned — not only when the asset filter is active — so the
    # footer's «всего» stays the plan's row count under any filter.
    #
    # Deliberately NOT cached: a token that would keep it correct across every
    # write path (bulk import, undo replay, direct SQL) costs more than the
    # count itself at 306k rows — see `read_cache`.
    total, total_all, dense, anchor_offset = await _count_plan_scope(session, plan.id, row_condition, anchor_position)
    # Keyset pagination, not OFFSET. `OFFSET n` walks n index entries — 2 seconds
    # at n=150k on the 306k-row plan — while a seek is one index hop whatever n
    # is. The client addresses rows by their FILTERED index, so the first row of
    # a window is resolved in a scope where the seek is cheap:
    #   * proven dense scope — the grid index IS the «№» (`position`), so the window
    #     starts at `position > anchor_position_of_offset`;
    #   * otherwise resolve the anchor using an index-only OFFSET query.
    window_condition = row_condition
    if offset > 0 and not sorting:
        anchor = await _window_anchor_position(
            session, row_condition=row_condition, offset=offset, positions_are_dense=dense
        )
        if anchor is None:
            baseline = await _baseline_boundary(session) if plan.state == RPlanState.WORKING else None
            return _empty_plan_window(
                plan,
                baseline_boundary=baseline,
                total=total,
                total_all=total_all,
                anchor_offset=anchor_offset,
            )
        window_condition = row_condition & (col(RenovationPlanRow.position) > anchor)
    rows_query = (
        select(RenovationPlanRow, RAsset)
        .outerjoin(RAsset, col(RAsset.id) == col(RenovationPlanRow.asset_id))
        .where(window_condition)
        .order_by(*_plan_order_by(sorting))
    )
    if sorting:
        # A sorted scope is ordered by arbitrary expressions, so the stored
        # position cannot serve as a seek key. The grid's offset is bounded by
        # its virtualized window; retain the fast keyset path for the default
        # plan order above.
        rows_query = rows_query.offset(offset)
    rows = (await session.exec(rows_query.limit(limit))).all()
    baseline_boundary = await _baseline_boundary(session) if plan.state == RPlanState.WORKING else None
    return RenovationPlanRowsRead(
        id=plan.id,
        state=plan.state.value,
        baselineGeneration=plan.baseline_generation,
        updatedAt=plan.updated_at,
        updatedBy=plan.updated_by,
        rows=[_plan_row_read(row, asset, label_map) for row, asset in rows],
        total=total,
        baselineBoundary=baseline_boundary,
        totalAll=total_all,
        anchorOffset=anchor_offset,
    )


async def read_plan_summary(
    session: AsyncSession,
    assets: list[RAsset],
    *,
    plan_id: UUID | None = None,
    state: RPlanState = RPlanState.WORKING,
    asset_name: str | None = None,
    filters: list[RenovationColumnFilter] | None = None,
    position_from: int | None = None,
    position_to: int | None = None,
    time_zone: str | None = None,
) -> dict[str, float]:
    """
    Sum every additive numeric field over the filtered plan (the pinned summary row).

    Same scope as `read_plan_rows` (visible assets plus the header and
    row-number filters), so the totals always match what the grid shows. Only
    numeric fields are returned; an empty scope yields zeros. Fields whose sum
    is meaningless (`_SUMMARY_EXCLUDED_FIELDS`) are omitted — their summary
    cells stay empty.
    """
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
    row_condition = _plan_row_condition(
        plan,
        assets,
        asset_name=asset_name,
        filters=filters,
        label_map=label_map,
        position_from=position_from,
        position_to=position_to,
        time_zone=time_zone,
    )
    numeric = [
        meta.db_name
        for meta in field_metas()
        if meta.cell_type == "number" and meta.db_name not in _SUMMARY_EXCLUDED_FIELDS
    ]
    columns = [func.coalesce(func.sum(getattr(RenovationPlanRow, name)), 0) for name in numeric]
    sums = (await session.exec(select(*columns).select_from(RenovationPlanRow).where(row_condition))).one()
    return {name: float(value or 0) for name, value in zip(numeric, sums, strict=True)}


async def read_plan_versions(session: AsyncSession) -> list[RenovationPlanVersionRead]:
    """All renovation plan versions (newest first) with row counts."""
    project_id = await _renovation_project_id(session)
    if project_id is None:
        return []
    plans = (
        await session.exec(
            select(RenovationPlan)
            .where(col(RenovationPlan.project_id) == project_id)
            .order_by(col(RenovationPlan.created_at).desc())
        )
    ).all()
    plan_ids = [plan.id for plan in plans]
    counts = {
        count: row_count
        for count, row_count in (
            await session.exec(
                select(col(RenovationPlanRow.plan_id), func.count())
                .where(col(RenovationPlanRow.plan_id).in_(plan_ids))
                .group_by(col(RenovationPlanRow.plan_id))
            )
        ).all()
    }
    return [
        RenovationPlanVersionRead(
            id=plan.id,
            state=plan.state.value,
            baselineGeneration=plan.baseline_generation,
            rowCount=counts.get(plan.id, 0),
            createdAt=plan.created_at,
            createdBy=plan.created_by,
            updatedAt=plan.updated_at,
            updatedBy=plan.updated_by,
        )
        for plan in plans
    ]


async def read_plan_diff(session: AsyncSession, *, plan_id: UUID, assets: list[RAsset]) -> RenovationDiffRead:
    """Cell diff of an archived version vs the previous archived version."""
    plan = await session.get(RenovationPlan, plan_id)
    if plan is None:
        raise _ERR_PLAN_NOT_FOUND
    if plan.state != RPlanState.ARCHIVED:
        raise _ERR_DIFF_ARCHIVED_ONLY
    previous = await _previous_archived_plan(session, plan.created_at)
    if previous is None:
        return RenovationDiffRead(planId=plan.id, comparedToPlanId=None)
    label_map = await _reference_labels(session)
    target = await _rows_by_position(session, plan.id, assets)
    before = await _rows_by_position(session, previous.id, assets)
    diff_rows: list[RenovationDiffRowRead] = []
    for position, (row, asset) in target.items():
        prev = before.get(position)
        cells: list[RenovationDiffCellRead] = []
        if prev is None:
            for meta in field_metas():
                if meta.db_name in _VIRTUAL_FIELDS:
                    continue
                if meta.db_name == "work_or_repair_code":
                    value = _row_renovation_id(row, asset, label_map)[0]
                else:
                    value = _row_value_label(row, meta, label_map)
                if value is not None:
                    cells.append(RenovationDiffCellRead(field=meta.db_name, newValue=value))
        else:
            for meta in field_metas():
                if meta.db_name in _VIRTUAL_FIELDS:
                    continue
                new_value = _row_value_label(row, meta, label_map)
                old_value = _row_value_label(prev[0], meta, label_map)
                if new_value != old_value:
                    cells.append(RenovationDiffCellRead(field=meta.db_name, oldValue=old_value, newValue=new_value))
        diff_rows.append(
            RenovationDiffRowRead(
                rowId=row.id,
                position=position,
                assetName=asset.name,
                isNew=prev is None,
                cells=cells,
            )
        )
    deleted = [
        _plan_row_read(row, asset, label_map) for position, (row, asset) in before.items() if position not in target
    ]
    deleted.sort(key=lambda item: item.position)
    return RenovationDiffRead(
        planId=plan.id,
        comparedToPlanId=previous.id,
        rows=diff_rows,
        deletedRows=deleted,
    )
