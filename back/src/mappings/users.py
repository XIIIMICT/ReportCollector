"""Project members of «Мэппинги»: admin-only, with a journaled role change."""

from datetime import UTC, datetime
from typing import NoReturn
from uuid import UUID, uuid4

from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.auth.emails import normalize_email
from src.auth.models import Project, ProjectRole, User, UserRole
from src.collab.journal import AppliedCell
from src.collab.locking import project_write
from src.common.user_ordering import user_order_columns

from .constants import MAPPINGS_PROJECT_KEY
from .errors import MappingsNotFoundError, MappingsValidationError
from .schemas import MappingsUserCreateRequest, MappingsUserRowRead, MappingsUserUpdateRequest

_SELF_EDIT = "Нельзя менять свою роль — иначе можно потерять доступ к проекту."
_SELF_DELETE = "Нельзя удалить себя из проекта."


def _invalid(message: str) -> NoReturn:
    raise MappingsValidationError(message)


async def _project_id(session: AsyncSession) -> UUID:
    project = (await session.exec(select(Project.id).where(col(Project.key) == MAPPINGS_PROJECT_KEY))).first()
    if project is None:
        _invalid("Проект «Мэппинги» не найден.")
    return project


def _row_read(person: User, link: UserRole) -> MappingsUserRowRead:
    return MappingsUserRowRead(
        id=person.id,
        email=str(person.email or ""),
        fullname=person.name or "",
        role=link.role,
        createdAt=link.created_at,
        updatedAt=link.updated_at,
        updatedBy=str(link.updated_by or ""),
        lastAuthenticatedAt=person.last_authenticated_at,
    )


def _snapshot(read: MappingsUserRowRead) -> dict[str, object]:
    return {
        "email": read.email,
        "fullname": read.fullname,
        "role": read.role.value,
    }


async def read_mapping_users(
    session: AsyncSession,
    *,
    row_ids: list[UUID] | None = None,
) -> list[MappingsUserRowRead]:
    """Return project members, active first and then by name."""
    project_id = await _project_id(session)
    query = (
        select(User, UserRole)
        .join(UserRole, col(UserRole.user_id) == col(User.id))
        .where(col(UserRole.project_id) == project_id, col(User.is_deleted).is_(False))
        .order_by(*user_order_columns(User.name, User.email, User.id))
    )
    if row_ids is not None:
        query = query.where(col(User.id).in_(row_ids))
    return [_row_read(person, link) for person, link in (await session.exec(query)).all()]


@project_write(MAPPINGS_PROJECT_KEY, exclusive=True)
async def create_mapping_user(
    session: AsyncSession,
    *,
    request: MappingsUserCreateRequest,
    editor: User,
) -> tuple[MappingsUserRowRead, list[AppliedCell]]:
    """Add a (possibly new) app user to the project with an admin/blocked role."""
    project_id = await _project_id(session)
    email = normalize_email(str(request.email))
    person = (await session.exec(select(User).where(func.lower(col(User.email)) == email))).one_or_none()
    if person is not None and await session.get(UserRole, (person.id, project_id)) is not None:
        _invalid("Этот пользователь уже есть в проекте.")
    if person is None:
        person = User(
            id=uuid4(),
            email=email,
            name=request.fullname,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        session.add(person)
        await session.flush()
    elif request.fullname is not None and request.fullname.strip():
        person.name = request.fullname.strip()
        session.add(person)
    role = ProjectRole.ADMIN if request.role == "admin" else ProjectRole.BLOCKED
    link = UserRole(
        user_id=person.id,
        project_id=project_id,
        role=role,
        is_active=role != ProjectRole.BLOCKED,
        created_at=person.created_at,
        updated_at=person.updated_at,
        updater_user_id=editor.id,
    )
    session.add(link)
    await session.flush()
    read = _row_read(person, link)
    return read, [
        AppliedCell(
            target_table="app_users",
            row_id=person.id,
            field="__created",
            old_value=None,
            new_value=_snapshot(read),
        )
    ]


@project_write(MAPPINGS_PROJECT_KEY, exclusive=True)
async def update_mapping_user(
    session: AsyncSession,
    *,
    user_id: UUID,
    request: MappingsUserUpdateRequest,
    editor: User,
) -> tuple[MappingsUserRowRead, list[AppliedCell]]:
    """Change a member's name and/or role; `is_active` is derived from the role."""
    if user_id == editor.id:
        _invalid(_SELF_EDIT)
    if request.fullname is not None:
        _invalid("ФИО нельзя редактировать в справочнике пользователей.")
    project_id = await _project_id(session)
    link = await session.get(UserRole, (user_id, project_id))
    person = await session.get(User, user_id)
    if link is None or person is None or person.is_deleted:
        message = "Пользователь проекта не найден."
        raise MappingsNotFoundError(message)
    applied: list[AppliedCell] = []
    if request.fullname is not None and request.fullname.strip() and request.fullname != person.name:
        applied.append(
            AppliedCell(
                target_table="app_users",
                row_id=user_id,
                field="fullname",
                old_value=person.name or "",
                new_value=request.fullname,
            )
        )
        person.name = request.fullname
        session.add(person)
    if request.role is not None:
        role = ProjectRole.ADMIN if request.role == "admin" else ProjectRole.BLOCKED
        if role != link.role:
            applied.append(
                AppliedCell(
                    target_table="app_users",
                    row_id=user_id,
                    field="role",
                    old_value=link.role.value,
                    new_value=role.value,
                )
            )
            link.role = role
            link.is_active = role != ProjectRole.BLOCKED
            session.add(link)
    await session.flush()
    return _row_read(person, link), applied


@project_write(MAPPINGS_PROJECT_KEY, exclusive=True)
async def delete_mapping_user(session: AsyncSession, *, user_id: UUID, editor: User) -> list[AppliedCell]:
    """Remove a member; undo restores the same role and activity."""
    if user_id == editor.id:
        _invalid(_SELF_DELETE)
    project_id = await _project_id(session)
    link = await session.get(UserRole, (user_id, project_id))
    person = await session.get(User, user_id)
    if link is None or person is None:
        message = "Пользователь проекта не найден."
        raise MappingsNotFoundError(message)
    snapshot = _snapshot(_row_read(person, link))
    await session.delete(link)
    await session.flush()
    return [
        AppliedCell(
            target_table="app_users",
            row_id=user_id,
            field="__created",
            old_value=snapshot,
            new_value=None,
        )
    ]


async def apply_mapping_user_value(
    session: AsyncSession,
    *,
    user_id: UUID,
    field: str,
    value: object,
    editor: User,
) -> None:
    """Replay a create/edit/delete of a project member for undo/redo."""
    project_id = await _project_id(session)
    link = await session.get(UserRole, (user_id, project_id))
    person = await session.get(User, user_id)
    if field == "__created":
        if value is None:
            if link is not None:
                await session.delete(link)
                await session.flush()
            return
        if not isinstance(value, dict):
            _invalid("Некорректное действие над пользователем проекта.")
        if person is None:
            person = User(id=user_id, email=str(value["email"]), name=str(value.get("fullname") or ""))
            session.add(person)
            await session.flush()
        role = ProjectRole(value.get("role", "admin"))
        link = UserRole(
            user_id=user_id,
            project_id=project_id,
            role=role,
            is_active=role != ProjectRole.BLOCKED,
            updater_user_id=editor.id,
        )
        session.add(link)
        await session.flush()
        return
    if link is None or person is None:
        message = "Пользователь проекта не найден."
        raise MappingsNotFoundError(message)
    if field == "fullname" and isinstance(value, str):
        person.name = value
        session.add(person)
    elif field == "role":
        role = ProjectRole(str(value))
        link.role = role
        link.is_active = role != ProjectRole.BLOCKED
        session.add(link)
    await session.flush()
