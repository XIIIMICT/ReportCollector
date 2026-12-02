"""
Seed the «Мэппинги» data maintained on our side.

The external `dict` dictionaries are NEVER touched: `product_groups`, `uom`
and `orgs` belong to the corporate database and this application only reads
them. This script ensures the `mappings` project row (migration 0046 normally
creates it) and the project administrator link for Евтушенко, without touching
his identity or his memberships in other projects.

Idempotent: running it again creates nothing and only re-activates the admin
link if it was disabled. No mapping rows are seeded: they are authored in the
grid, and a demo row would need real corporate dictionary UUIDs.
"""

import asyncio
from datetime import UTC, datetime

from sqlalchemy import func
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.auth.models import Project, ProjectRole, User, UserRole
from src.database import async_session_factory
from src.mappings.constants import MAPPINGS_PROJECT_KEY, MAPPINGS_PROJECT_NAME

MAPPINGS_ADMIN_EMAILS: tuple[str, ...] = ("evtushenko.sn@ruschem.ru",)
MAPPINGS_ADMIN_NAME = "Евтушенко Сергей Николаевич"


async def seed_mappings(session: AsyncSession) -> dict[str, int]:
    """Ensure the project and its administrator membership."""
    now = datetime.now(UTC)
    project = (await session.exec(select(Project).where(col(Project.key) == MAPPINGS_PROJECT_KEY))).one_or_none()
    if project is None:
        project = Project(key=MAPPINGS_PROJECT_KEY, name=MAPPINGS_PROJECT_NAME, created_at=now)
        session.add(project)
        await session.flush()

    admins_created = 0
    admins_activated = 0
    for email in MAPPINGS_ADMIN_EMAILS:
        person = (await session.exec(select(User).where(func.lower(col(User.email)) == email))).one_or_none()
        if person is None:
            person = User(email=email, name=MAPPINGS_ADMIN_NAME, created_at=now, updated_at=now)
            session.add(person)
            await session.flush()
            admins_created += 1
        link = await session.get(UserRole, (person.id, project.id))
        if link is None:
            session.add(
                UserRole(
                    user_id=person.id,
                    project_id=project.id,
                    role=ProjectRole.ADMIN,
                    is_active=True,
                    created_at=now,
                    updated_at=now,
                )
            )
            admins_activated += 1
        else:
            changed = link.role != ProjectRole.ADMIN or not link.is_active
            link.role = ProjectRole.ADMIN
            link.is_active = True
            session.add(link)
            if changed:
                admins_activated += 1
    await session.flush()
    return {"admins_created": admins_created, "admins_activated": admins_activated}


async def run() -> None:
    async with async_session_factory() as session:
        result = await seed_mappings(session)
        await session.commit()
    print(
        "Сидирование мэппингов завершено: "
        f"администраторов создано={result['admins_created']}, "
        f"связей активировано={result['admins_activated']}."
    )


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
