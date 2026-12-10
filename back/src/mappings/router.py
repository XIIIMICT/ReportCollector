"""«Мэппинги» API: the mapping table plus its three read-only `dict` dictionaries."""

from collections.abc import Sequence
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlmodel.ext.asyncio.session import AsyncSession

from src.auth.router import read_signed_identity
from src.auth.service import CurrentUserIdentity
from src.collab.events import publish_cell_changed, publish_rows_changed
from src.collab.journal import AppliedCell, record_cell_updates
from src.collab.persistence import JournalStore
from src.collab.schemas import UndoConflictRead, UndoRequest, UndoResponse, UndoStateRead
from src.collab.undo import UndoOutcome, redo_last_undo, undo_last_edit
from src.common.export import ExportValidationError
from src.database import get_session
from src.downloads import XLSX_MEDIA_TYPE

from .constants import (
    MAPPINGS_PROJECT_KEY,
    MAPPINGS_SECTION_ORGS,
    MAPPINGS_SECTION_PRODUCERS,
    MAPPINGS_SECTION_PRODUCT_GROUPS,
    MAPPINGS_SECTION_ROWS,
    MAPPINGS_SECTION_UOM,
    MAPPINGS_SECTION_USERS,
)
from .dictionaries import (
    read_allowed_units,
    read_nomenclature,
    read_orgs,
    read_product_groups,
    read_products,
    read_uom,
)
from .errors import (
    MappingsNotFoundError,
    MappingsSourceUnavailableError,
    MappingsValidationError,
    NoMappingsAccessError,
)
from .export import render_workbook, validate_request
from .models import ProductGroupMapping, ProductProducerMapping
from .producers import (
    create_mapping as create_producer_mapping,
)
from .producers import (
    delete_mapping as delete_producer_mapping,
)
from .producers import (
    mapping_snapshot as producer_mapping_snapshot,
)
from .producers import (
    read_mapping_row as read_producer_mapping_row,
)
from .producers import (
    read_mapping_rows as read_producer_mapping_rows,
)
from .producers import (
    update_mapping_cell as update_producer_mapping_cell,
)
from .rows import (
    create_mapping,
    delete_mapping,
    mapping_snapshot,
    read_mapping_row,
    read_mapping_rows,
    update_mapping_cell,
)
from .schemas import (
    MappingsAllowedUnitRead,
    MappingsDictionaryRead,
    MappingsExportViewRequest,
    MappingsNomenclatureRowRead,
    MappingsOrgRowRead,
    MappingsProductGroupRowRead,
    MappingsProductRowRead,
    MappingsUomRowRead,
    MappingsUserCreateRequest,
    MappingsUserRowRead,
    MappingsUserUpdateRequest,
    ProductGroupMappingCellUpdate,
    ProductGroupMappingCreateRequest,
    ProductGroupMappingRowRead,
    ProductGroupMappingViewRead,
    ProductProducerMappingCellUpdate,
    ProductProducerMappingCreateRequest,
    ProductProducerMappingRowRead,
    ProductProducerMappingViewRead,
)
from .service import MappingsMembership, resolve_mappings_access
from .users import create_mapping_user, delete_mapping_user, read_mapping_users, update_mapping_user

router = APIRouter(prefix="/mappings", tags=["mappings"])

SessionDependency = Annotated[AsyncSession, Depends(get_session, scope="function")]
IdentityDependency = Annotated[CurrentUserIdentity, Depends(read_signed_identity)]


class MappingsAccess:
    """Resolved administrator access to the «Мэппинги» project."""

    def __init__(self, *, membership: MappingsMembership) -> None:
        self.user = membership.user
        self.role = membership.role
        self.is_admin = membership.is_admin


async def require_mappings_admin(
    session: SessionDependency,
    identity: IdentityDependency,
) -> MappingsAccess:
    """Only an active project administrator may use «Мэппинги» in this phase."""
    try:
        membership = await resolve_mappings_access(session, identity)
    except NoMappingsAccessError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Нет доступа к проекту «Мэппинги».",
        ) from error
    return MappingsAccess(membership=membership)


AdminDependency = Annotated[MappingsAccess, Depends(require_mappings_admin)]


# ─── Read-only dictionaries ─────────────────────────────────────────────────


@router.get("/dictionaries/product-groups", response_model=MappingsDictionaryRead[MappingsProductGroupRowRead])
async def get_product_groups(
    session: SessionDependency,
    _access: AdminDependency,
) -> MappingsDictionaryRead[MappingsProductGroupRowRead]:
    """Return the immutable `dict.product_groups` options (demo rows if absent)."""
    return await read_product_groups(session)


@router.get("/dictionaries/nomenclature", response_model=MappingsDictionaryRead[MappingsNomenclatureRowRead])
async def get_nomenclature(
    session: SessionDependency,
    _access: AdminDependency,
) -> MappingsDictionaryRead[MappingsNomenclatureRowRead]:
    """Return the «Номенклатура» tree: product groups and their products."""
    return await read_nomenclature(session)


@router.get("/dictionaries/uom", response_model=MappingsDictionaryRead[MappingsUomRowRead])
async def get_uom(
    session: SessionDependency,
    _access: AdminDependency,
) -> MappingsDictionaryRead[MappingsUomRowRead]:
    """Return the immutable `dict.uom` options (demo rows if absent)."""
    return await read_uom(session)


@router.get("/dictionaries/allowed-units", response_model=MappingsDictionaryRead[MappingsAllowedUnitRead])
async def get_allowed_units(
    session: SessionDependency,
    _access: AdminDependency,
) -> MappingsDictionaryRead[MappingsAllowedUnitRead]:
    return await read_allowed_units(session)


@router.get("/dictionaries/products", response_model=MappingsDictionaryRead[MappingsProductRowRead])
async def get_products(
    session: SessionDependency,
    _access: AdminDependency,
) -> MappingsDictionaryRead[MappingsProductRowRead]:
    """Return the group→unit pairs that constrain the unit picker."""
    return await read_products(session)


@router.get("/dictionaries/orgs", response_model=MappingsDictionaryRead[MappingsOrgRowRead])
async def get_orgs(
    session: SessionDependency,
    _access: AdminDependency,
) -> MappingsDictionaryRead[MappingsOrgRowRead]:
    """Return the immutable `dict.orgs` options (the same source as «Логистика»)."""
    return await read_orgs(session)


# ─── Excel export ───────────────────────────────────────────────────────────


async def _export_rows(session: AsyncSession, request: MappingsExportViewRequest) -> Sequence[BaseModel]:
    """Load the rows of the exported section (visible rows are filtered by id)."""
    if request.section == MAPPINGS_SECTION_ROWS:
        rows: Sequence[BaseModel] = await read_mapping_rows(session)
    elif request.section == MAPPINGS_SECTION_PRODUCERS:
        rows = await read_producer_mapping_rows(session)
    elif request.section == MAPPINGS_SECTION_USERS:
        if request.rowIds is None:
            rows = await read_mapping_users(session)
        else:
            rows = await read_mapping_users(session, row_ids=[UUID(value) for value in request.rowIds])
    else:
        payload = {
            MAPPINGS_SECTION_PRODUCT_GROUPS: read_nomenclature,
            MAPPINGS_SECTION_UOM: read_uom,
            MAPPINGS_SECTION_ORGS: read_orgs,
        }[request.section]
        rows = list((await payload(session)).rows)
    if request.rowIds is not None:
        wanted = set(request.rowIds)
        rows = [row for row in rows if str(getattr(row, "id", "")) in wanted]
    return rows


@router.post("/export")
async def export_section(
    request: MappingsExportViewRequest,
    session: SessionDependency,
    _access: AdminDependency,
) -> Response:
    """Render one «Мэппинги» grid as XLSX («вся» / «видимая»)."""
    try:
        validate_request(request)
    except ExportValidationError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    rows = await _export_rows(session, request)
    payload = render_workbook(request, rows)
    quoted = quote(request.fileName)
    return Response(
        content=payload,
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f"attachment; filename=\"{quoted}\"; filename*=UTF-8''{quoted}"},
    )


# ─── «Мэппинги групп продукции» (the main table) ────────────────────────────


async def _record_updates(
    session: AsyncSession,
    *,
    access: MappingsAccess,
    applied: list[AppliedCell],
    session_id: str,
    section: str = MAPPINGS_SECTION_ROWS,
) -> None:
    """Journal one edit and fan it out to the section's collaboration room."""
    if not applied:
        return
    if session_id:
        await record_cell_updates(
            JournalStore(session),
            user_id=access.user.id,
            user_name=access.user.name or "",
            project_key=MAPPINGS_PROJECT_KEY,
            section=section,
            report_month=None,
            session_id=session_id,
            applied=applied,
        )
    await publish_cell_changed(
        JournalStore(session),
        project_key=MAPPINGS_PROJECT_KEY,
        section=section,
        report_month=None,
        user_id=access.user.id,
        user_name=access.user.name or "",
        user_email=access.user.email or "",
        cells=applied,
    )


@router.get("/rows", response_model=ProductGroupMappingViewRead)
async def get_rows(
    session: SessionDependency,
    _access: AdminDependency,
) -> ProductGroupMappingViewRead:
    """Return the whole mapping table with labels resolved from `dict`."""
    try:
        return ProductGroupMappingViewRead(rows=await read_mapping_rows(session))
    except MappingsSourceUnavailableError as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error


@router.post("/rows", response_model=ProductGroupMappingRowRead, status_code=status.HTTP_201_CREATED)
async def post_row(
    request: ProductGroupMappingCreateRequest,
    session: SessionDependency,
    access: AdminDependency,
    session_id: str = "",
) -> ProductGroupMappingRowRead:
    """Insert a complete mapping row (the draft row is completed on the client)."""
    try:
        row, read = await create_mapping(session, request=request, editor=access.user)
    except MappingsValidationError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    except MappingsNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except MappingsSourceUnavailableError as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    await _record_updates(
        session,
        access=access,
        session_id=session_id,
        applied=[
            AppliedCell(
                target_table=ProductGroupMapping.__tablename__,
                row_id=row.id,
                field="__created",
                old_value=None,
                new_value=mapping_snapshot(row),
            )
        ],
    )
    await publish_rows_changed(
        JournalStore(session),
        project_key=MAPPINGS_PROJECT_KEY,
        section=MAPPINGS_SECTION_ROWS,
        report_month=None,
        user_id=access.user.id,
        user_name=access.user.name or "",
        user_email=access.user.email or "",
    )
    return read


@router.patch("/rows/{row_id}", response_model=ProductGroupMappingRowRead)
async def patch_row(
    row_id: UUID,
    request: ProductGroupMappingCellUpdate,
    session: SessionDependency,
    access: AdminDependency,
    session_id: str = "",
) -> ProductGroupMappingRowRead:
    """Edit one cell of a mapping row (journal + room fan-out)."""
    try:
        old_value, new_value = await update_mapping_cell(
            session, row_id=row_id, field=request.field, value=request.value, editor=access.user
        )
        read = await read_mapping_row(session, row_id)
    except MappingsValidationError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    except MappingsNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except MappingsSourceUnavailableError as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    await _record_updates(
        session,
        access=access,
        session_id=session_id,
        applied=[
            AppliedCell(
                target_table=ProductGroupMapping.__tablename__,
                row_id=row_id,
                field=request.field,
                old_value=old_value,
                new_value=new_value,
            )
        ],
    )
    return read


@router.delete("/rows/{row_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_row_endpoint(
    row_id: UUID,
    session: SessionDependency,
    access: AdminDependency,
    session_id: str = "",
) -> None:
    """Delete a mapping row (journaled as an existence action)."""
    try:
        snapshot = await delete_mapping(session, row_id=row_id)
    except MappingsNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    if session_id:
        # The row is gone: undo restores the snapshot, redo deletes it again.
        await record_cell_updates(
            JournalStore(session),
            user_id=access.user.id,
            user_name=access.user.name or "",
            project_key=MAPPINGS_PROJECT_KEY,
            section=MAPPINGS_SECTION_ROWS,
            report_month=None,
            session_id=session_id,
            applied=[
                AppliedCell(
                    target_table=ProductGroupMapping.__tablename__,
                    row_id=row_id,
                    field="__created",
                    old_value=snapshot,
                    new_value=None,
                )
            ],
        )
    await publish_rows_changed(
        JournalStore(session),
        project_key=MAPPINGS_PROJECT_KEY,
        section=MAPPINGS_SECTION_ROWS,
        report_month=None,
        user_id=access.user.id,
        user_name=access.user.name or "",
        user_email=access.user.email or "",
    )


@router.get("/rows/undo-state", response_model=UndoStateRead)
async def rows_undo_state(
    session: SessionDependency,
    access: AdminDependency,
    session_id: str = "",
    section: str = MAPPINGS_SECTION_ROWS,
) -> UndoStateRead:
    """Undo/redo availability of the current editor's mapping history."""
    can_undo, can_redo = await JournalStore(session).undo_state(str(access.user.id), session_id, f"{section}/")
    return UndoStateRead(canUndo=can_undo > 0, canRedo=can_redo > 0)


@router.post("/rows/undo", response_model=UndoResponse)
async def rows_undo(
    session: SessionDependency,
    access: AdminDependency,
    session_id: str,
    request: UndoRequest | None = None,
) -> UndoResponse:
    """Undo the current editor's last mapping edit."""
    section = request.section if request is not None and request.section else MAPPINGS_SECTION_ROWS
    outcome = await undo_last_edit(
        session,
        user=access.user,
        store=JournalStore(session),
        scope=f"{section}/",
        session_id=session_id,
        skip_action_id=request.skipActionId if request is not None else None,
        project_key=MAPPINGS_PROJECT_KEY,
    )
    return await _undo_response(session, outcome, access=access)


@router.post("/rows/redo", response_model=UndoResponse)
async def rows_redo(
    session: SessionDependency,
    access: AdminDependency,
    session_id: str,
    request: UndoRequest | None = None,
) -> UndoResponse:
    """Redo the current editor's oldest undone mapping edit."""
    section = request.section if request is not None and request.section else MAPPINGS_SECTION_ROWS
    outcome = await redo_last_undo(
        session,
        user=access.user,
        store=JournalStore(session),
        scope=f"{section}/",
        session_id=session_id,
        skip_action_id=request.skipActionId if request is not None else None,
        project_key=MAPPINGS_PROJECT_KEY,
    )
    return await _undo_response(session, outcome, access=access)


async def _undo_response(
    session: AsyncSession,
    outcome: UndoOutcome,
    *,
    access: MappingsAccess,
) -> UndoResponse:
    """Undo/redo outcome in the shared shape, published to the mapping room."""
    if outcome.applied and outcome.applied_cells:
        await publish_cell_changed(
            JournalStore(session),
            project_key=MAPPINGS_PROJECT_KEY,
            section=outcome.section or MAPPINGS_SECTION_ROWS,
            report_month=None,
            user_id=access.user.id,
            user_name=access.user.name or "",
            user_email=access.user.email or "",
            cells=outcome.applied_cells,
        )
    if not outcome.applied:
        conflict = outcome.conflict
        return UndoResponse(
            applied=False,
            reason=outcome.reason,
            conflicts=(
                [
                    UndoConflictRead(
                        rowId=conflict.row_id,
                        field=conflict.field,
                        user=conflict.user_name,
                        actionId=conflict.action_id,
                        reason=conflict.reason,
                    )
                ]
                if conflict is not None
                else []
            ),
        )
    cells = outcome.applied_cells
    if not cells:
        return UndoResponse(applied=True, reason="applied", section=outcome.section)
    return UndoResponse(
        applied=True,
        reason="applied",
        section=outcome.section,
        rowId=cells[0].row_id,
        field=cells[0].field,
        value=cells[0].new_value,
        revision=cells[0].revision,
    )


# ─── «Мэппинги продуктов и производителей» (the second main table) ─────────


@router.get("/producer-rows", response_model=ProductProducerMappingViewRead)
async def get_producer_rows(
    session: SessionDependency,
    _access: AdminDependency,
) -> ProductProducerMappingViewRead:
    """Return the whole product-producer table with `dict` labels resolved."""
    try:
        return ProductProducerMappingViewRead(rows=await read_producer_mapping_rows(session))
    except MappingsSourceUnavailableError as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error


@router.post("/producer-rows", response_model=ProductProducerMappingRowRead, status_code=status.HTTP_201_CREATED)
async def post_producer_row(
    request: ProductProducerMappingCreateRequest,
    session: SessionDependency,
    access: AdminDependency,
    session_id: str = "",
) -> ProductProducerMappingRowRead:
    """Insert a complete product-producer mapping row."""
    try:
        row, read = await create_producer_mapping(session, request=request, editor=access.user)
    except MappingsValidationError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    except MappingsNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except MappingsSourceUnavailableError as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    await _record_updates(
        session,
        access=access,
        session_id=session_id,
        section=MAPPINGS_SECTION_PRODUCERS,
        applied=[
            AppliedCell(
                target_table=ProductProducerMapping.__tablename__,
                row_id=row.id,
                field="__created",
                old_value=None,
                new_value=producer_mapping_snapshot(row),
            )
        ],
    )
    await publish_rows_changed(
        JournalStore(session),
        project_key=MAPPINGS_PROJECT_KEY,
        section=MAPPINGS_SECTION_PRODUCERS,
        report_month=None,
        user_id=access.user.id,
        user_name=access.user.name or "",
        user_email=access.user.email or "",
    )
    return read


@router.patch("/producer-rows/{row_id}", response_model=ProductProducerMappingRowRead)
async def patch_producer_row(
    row_id: UUID,
    request: ProductProducerMappingCellUpdate,
    session: SessionDependency,
    access: AdminDependency,
    session_id: str = "",
) -> ProductProducerMappingRowRead:
    """Edit one cell of a product-producer mapping row."""
    try:
        old_value, new_value = await update_producer_mapping_cell(
            session, row_id=row_id, field=request.field, value=request.value, editor=access.user
        )
        read = await read_producer_mapping_row(session, row_id)
    except MappingsValidationError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    except MappingsNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except MappingsSourceUnavailableError as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    await _record_updates(
        session,
        access=access,
        session_id=session_id,
        section=MAPPINGS_SECTION_PRODUCERS,
        applied=[
            AppliedCell(
                target_table=ProductProducerMapping.__tablename__,
                row_id=row_id,
                field=request.field,
                old_value=old_value,
                new_value=new_value,
            )
        ],
    )
    return read


@router.delete("/producer-rows/{row_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_producer_row_endpoint(
    row_id: UUID,
    session: SessionDependency,
    access: AdminDependency,
    session_id: str = "",
) -> None:
    """Delete a product-producer mapping row (journaled as an existence action)."""
    try:
        snapshot = await delete_producer_mapping(session, row_id=row_id)
    except MappingsNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    if session_id:
        await record_cell_updates(
            JournalStore(session),
            user_id=access.user.id,
            user_name=access.user.name or "",
            project_key=MAPPINGS_PROJECT_KEY,
            section=MAPPINGS_SECTION_PRODUCERS,
            report_month=None,
            session_id=session_id,
            applied=[
                AppliedCell(
                    target_table=ProductProducerMapping.__tablename__,
                    row_id=row_id,
                    field="__created",
                    old_value=snapshot,
                    new_value=None,
                )
            ],
        )
    await publish_rows_changed(
        JournalStore(session),
        project_key=MAPPINGS_PROJECT_KEY,
        section=MAPPINGS_SECTION_PRODUCERS,
        report_month=None,
        user_id=access.user.id,
        user_name=access.user.name or "",
        user_email=access.user.email or "",
    )


# ─── «Пользователи» (the admin-only project dictionary) ────────────────────


async def _record_user_updates(
    session: AsyncSession,
    *,
    access: MappingsAccess,
    applied: list[AppliedCell],
    session_id: str,
) -> None:
    """Journal and fan out one member edit (the users room is admin-only)."""
    if not applied:
        return
    if session_id:
        await record_cell_updates(
            JournalStore(session),
            user_id=access.user.id,
            user_name=access.user.name or "",
            project_key=MAPPINGS_PROJECT_KEY,
            section=MAPPINGS_SECTION_USERS,
            report_month=None,
            session_id=session_id,
            applied=applied,
        )
    await publish_cell_changed(
        JournalStore(session),
        project_key=MAPPINGS_PROJECT_KEY,
        section=MAPPINGS_SECTION_USERS,
        report_month=None,
        user_id=access.user.id,
        user_name=access.user.name or "",
        user_email=access.user.email or "",
        cells=applied,
    )


@router.get("/users", response_model=list[MappingsUserRowRead])
async def get_users(
    session: SessionDependency,
    _access: AdminDependency,
) -> list[MappingsUserRowRead]:
    """Return the project members (administrators only)."""
    return await read_mapping_users(session)


@router.post("/users", response_model=MappingsUserRowRead, status_code=status.HTTP_201_CREATED)
async def post_user(
    request: MappingsUserCreateRequest,
    session: SessionDependency,
    access: AdminDependency,
    session_id: str = "",
) -> MappingsUserRowRead:
    """Add a member to the project."""
    try:
        row, applied = await create_mapping_user(session, request=request, editor=access.user)
    except MappingsValidationError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    await _record_user_updates(session, access=access, applied=applied, session_id=session_id)
    await publish_rows_changed(
        JournalStore(session),
        project_key=MAPPINGS_PROJECT_KEY,
        section=MAPPINGS_SECTION_USERS,
        report_month=None,
        user_id=access.user.id,
        user_name=access.user.name or "",
        user_email=access.user.email or "",
    )
    return row


@router.patch("/users/{user_id}", response_model=MappingsUserRowRead)
async def patch_user(
    user_id: UUID,
    request: MappingsUserUpdateRequest,
    session: SessionDependency,
    access: AdminDependency,
    session_id: str = "",
) -> MappingsUserRowRead:
    """Change a member's name or role (never your own role)."""
    try:
        row, applied = await update_mapping_user(session, user_id=user_id, request=request, editor=access.user)
    except MappingsValidationError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    except MappingsNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    await _record_user_updates(session, access=access, applied=applied, session_id=session_id)
    return row


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user_endpoint(
    user_id: UUID,
    session: SessionDependency,
    access: AdminDependency,
    session_id: str = "",
) -> None:
    """Remove a member (undo restores the same role and activity)."""
    try:
        applied = await delete_mapping_user(session, user_id=user_id, editor=access.user)
    except MappingsValidationError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    except MappingsNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    await _record_user_updates(session, access=access, applied=applied, session_id=session_id)
    await publish_rows_changed(
        JournalStore(session),
        project_key=MAPPINGS_PROJECT_KEY,
        section=MAPPINGS_SECTION_USERS,
        report_month=None,
        user_id=access.user.id,
        user_name=access.user.name or "",
        user_email=access.user.email or "",
    )


@router.get("/users/undo-state", response_model=UndoStateRead)
async def users_undo_state(
    session: SessionDependency,
    access: AdminDependency,
    session_id: str = "",
) -> UndoStateRead:
    """Undo/redo availability of the members dictionary."""
    can_undo, can_redo = await JournalStore(session).undo_state(
        str(access.user.id), session_id, f"{MAPPINGS_SECTION_USERS}/"
    )
    return UndoStateRead(canUndo=can_undo > 0, canRedo=can_redo > 0)


@router.post("/users/undo", response_model=UndoResponse)
async def users_undo(
    session: SessionDependency,
    access: AdminDependency,
    session_id: str,
    request: UndoRequest | None = None,
) -> UndoResponse:
    """Undo the last member edit."""
    outcome = await undo_last_edit(
        session,
        user=access.user,
        store=JournalStore(session),
        scope=f"{MAPPINGS_SECTION_USERS}/",
        session_id=session_id,
        skip_action_id=request.skipActionId if request is not None else None,
        project_key=MAPPINGS_PROJECT_KEY,
    )
    return await _user_undo_response(session, outcome, access=access)


@router.post("/users/redo", response_model=UndoResponse)
async def users_redo(
    session: SessionDependency,
    access: AdminDependency,
    session_id: str,
    request: UndoRequest | None = None,
) -> UndoResponse:
    """Redo the oldest undone member edit."""
    outcome = await redo_last_undo(
        session,
        user=access.user,
        store=JournalStore(session),
        scope=f"{MAPPINGS_SECTION_USERS}/",
        session_id=session_id,
        skip_action_id=request.skipActionId if request is not None else None,
        project_key=MAPPINGS_PROJECT_KEY,
    )
    return await _user_undo_response(session, outcome, access=access)


async def _user_undo_response(
    session: AsyncSession,
    outcome: UndoOutcome,
    *,
    access: MappingsAccess,
) -> UndoResponse:
    """Publish a replayed member edit to the admin-only users room."""
    if outcome.applied and outcome.applied_cells:
        await publish_cell_changed(
            JournalStore(session),
            project_key=MAPPINGS_PROJECT_KEY,
            section=MAPPINGS_SECTION_USERS,
            report_month=None,
            user_id=access.user.id,
            user_name=access.user.name or "",
            user_email=access.user.email or "",
            cells=outcome.applied_cells,
        )
    if not outcome.applied:
        conflict = outcome.conflict
        return UndoResponse(
            applied=False,
            reason=outcome.reason,
            conflicts=(
                [
                    UndoConflictRead(
                        rowId=conflict.row_id,
                        field=conflict.field,
                        user=conflict.user_name,
                        actionId=conflict.action_id,
                        reason=conflict.reason,
                    )
                ]
                if conflict is not None
                else []
            ),
        )
    return UndoResponse(applied=True, reason="applied", section=outcome.section)
