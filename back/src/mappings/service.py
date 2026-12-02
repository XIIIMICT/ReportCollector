"""«Мэппинги» access resolution: administrators only (blocked has no access)."""

from dataclasses import dataclass

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.auth.models import Project, ProjectRole, User, UserRole
from src.auth.service import CurrentUserIdentity, get_user_by_identity

from .constants import MAPPINGS_PROJECT_KEY
from .errors import NoMappingsAccessError


@dataclass
class MappingsMembership:
    """The current user's administrator membership of «Мэппинги»."""

    user: User
    role: ProjectRole

    @property
    def is_admin(self) -> bool:
        return self.role == ProjectRole.ADMIN


async def resolve_mappings_access(session: AsyncSession, identity: CurrentUserIdentity) -> MappingsMembership:
    """
    Resolve access to the project.

    Only an active `admin` link may use «Мэппинги» in this phase: `blocked` and
    a missing link are both refused. The role check happens here, never in the
    UI alone, so a stale client cannot reopen a revoked session.
    """
    user = await get_user_by_identity(session, identity)
    if user is None or user.is_deleted:
        raise NoMappingsAccessError
    role = (
        await session.exec(
            select(col(UserRole.role))
            .join(Project, col(Project.id) == col(UserRole.project_id))
            .where(
                col(UserRole.user_id) == user.id,
                col(Project.key) == MAPPINGS_PROJECT_KEY,
                col(UserRole.is_active).is_(True),
            )
        )
    ).first()
    if role != ProjectRole.ADMIN:
        raise NoMappingsAccessError
    return MappingsMembership(user=user, role=role)
