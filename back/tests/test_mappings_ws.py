"""The «Мэппинги» collaboration rooms: sections, admin gate and handshake."""

import asyncio
from typing import cast

import pytest
from conftest import signed_identity_headers
from fastapi import WebSocket
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from test_collab import FakeWebSocket

from src.auth.models import ProjectRole, User, UserRole
from src.auth.service import verify_signed_identity
from src.collab.access import (
    MAPPINGS_SECTIONS,
    PROJECT_ACCESS_ERRORS,
    RoomAccess,
    RoomAccessDeniedError,
)
from src.collab.ws import _resolve_mappings_access, mappings_ws
from src.mappings.constants import MAPPINGS_PROJECT_KEY
from src.mappings.errors import NoMappingsAccessError


def _access(section: str, *, email: str = "admin@example.ru") -> RoomAccess:
    headers = signed_identity_headers(email=email, name="Admin User")
    return RoomAccess(
        lambda: AsyncSession(None, expire_on_commit=False),  # replaced in the test below
        verify_signed_identity(headers),
        _resolve_mappings_access,
        MAPPINGS_PROJECT_KEY,
        section,
        None,
        None,
    )


@pytest.mark.parametrize("section", sorted(MAPPINGS_SECTIONS))
def test_mappings_declares_both_rooms(section: str) -> None:
    assert section in {"mappingsRows", "mappingsProducers", "mappingsUsers"}


@pytest.mark.parametrize("section", sorted(MAPPINGS_SECTIONS))
async def test_admin_resolves_every_mappings_room(db_session, section: str) -> None:
    policy = _access(section)
    policy.session_factory = lambda: AsyncSession(db_session.bind, expire_on_commit=False)
    async with policy.session_factory() as session:
        user, roles, assets, block = await policy.resolve(session)
    assert user.email == "admin@example.ru"
    assert roles == [ProjectRole.ADMIN]
    assert assets == []
    assert block is None


async def test_blocked_member_is_refused_by_the_resolver(db_session) -> None:
    from src.auth.models import Project

    project_id = (await db_session.exec(select(Project.id).where(Project.key == MAPPINGS_PROJECT_KEY))).one()
    member = User(email="blocked.mappings@example.ru", name="Blocked User")
    db_session.add(member)
    await db_session.flush()
    db_session.add(
        UserRole(
            user_id=member.id,
            project_id=project_id,
            role=ProjectRole.BLOCKED,
            is_active=False,
        )
    )
    await db_session.commit()
    headers = signed_identity_headers(email=member.email, name=member.name or "")
    with pytest.raises(NoMappingsAccessError):
        await _resolve_mappings_access(db_session, verify_signed_identity(headers))


def test_unknown_mappings_section_is_rejected() -> None:
    with pytest.raises(RoomAccessDeniedError):
        _access("mappingsPeriods")


def test_project_access_errors_covers_mappings() -> None:
    """Every WS catch site shares this tuple; a new project extends one constant."""
    assert NoMappingsAccessError in PROJECT_ACCESS_ERRORS


async def test_revoked_admin_messages_are_dropped_not_raising(db_session) -> None:
    """A mid-session revocation must not kill the writer or the whole room."""
    from src.auth.models import Project

    project_id = (await db_session.exec(select(Project.id).where(Project.key == MAPPINGS_PROJECT_KEY))).one()
    role = (
        await db_session.exec(
            select(UserRole).where(UserRole.project_id == project_id, UserRole.role == ProjectRole.ADMIN)
        )
    ).first()
    assert role is not None
    role.role = ProjectRole.BLOCKED
    role.is_active = False
    await db_session.commit()
    policy = _access("mappingsRows")
    policy.session_factory = lambda: AsyncSession(db_session.bind, expire_on_commit=False)
    message = {"type": "cell:changed", "rowId": "ignored", "field": "userValue", "value": "x"}
    assert await policy.filter_messages([message]) == []


@pytest.mark.parametrize("section", sorted(MAPPINGS_SECTIONS))
async def test_mappings_socket_accepts_the_admin_room(db_session, store, section: str) -> None:
    socket = FakeWebSocket(project=MAPPINGS_PROJECT_KEY)
    socket.query_params["section"] = section
    socket.query_params["reportMonth"] = ""
    task = asyncio.create_task(mappings_ws(cast("WebSocket", socket), db_session))
    await asyncio.sleep(0.05)
    assert socket.accepted, (socket.closed_code, socket.sent)
    assert socket.sent
    assert socket.sent[0]["type"] == "hello"
    assert socket.sent[0]["room"] == f"rm:mappings:{section}:"
    socket.disconnect = True
    await asyncio.wait_for(task, timeout=5)
