"""The shared add-user picker: project-scoped, sorted by full name."""

from conftest import signed_identity_headers
from httpx2 import AsyncClient
from sqlmodel import select

from src.auth.models import Project, ProjectRole, User, UserRole
from src.mappings.constants import MAPPINGS_PROJECT_KEY

ADMIN = signed_identity_headers(email="admin@example.ru", name="Admin User")
VIEWER = signed_identity_headers(email="viewer@example.ru", name="Viewer User")


async def _add_user(session, email: str, name: str, *, active: bool = False) -> User:
    person = User(email=email, name=name)
    session.add(person)
    await session.flush()
    project_id = (await session.exec(select(Project.id).where(Project.key == MAPPINGS_PROJECT_KEY))).one()
    session.add(
        UserRole(
            user_id=person.id,
            project_id=project_id,
            role=ProjectRole.ADMIN,
            is_active=active,
        )
    )
    await session.flush()
    return person


async def test_suggestions_are_admin_only_and_sorted(client: AsyncClient, db_session) -> None:
    forbidden = await client.get("/api/users/suggest", headers=VIEWER, params={"project": MAPPINGS_PROJECT_KEY})
    assert forbidden.status_code == 403

    await _add_user(db_session, "z.inactive@example.ru", "Зотова Зоя")
    await _add_user(db_session, "a.active@example.ru", "Антонов Андрей", active=True)
    await _add_user(db_session, "b.free@example.ru", "Борисов Борис")

    response = await client.get("/api/users/suggest", headers=ADMIN, params={"project": MAPPINGS_PROJECT_KEY, "q": ""})
    assert response.status_code == 200, response.text
    emails = [row["email"] for row in response.json()]
    assert "a.active@example.ru" not in emails  # already assigned
    assert emails.index("b.free@example.ru") < emails.index("z.inactive@example.ru")

    filtered = await client.get(
        "/api/users/suggest",
        headers=ADMIN,
        params={"project": MAPPINGS_PROJECT_KEY, "q": "зот"},
    )
    assert [row["email"] for row in filtered.json()] == ["z.inactive@example.ru"]
