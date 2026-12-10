"""The shared add-user picker: project-scoped, sorted by full name."""

from conftest import signed_identity_headers
from httpx2 import AsyncClient
from sqlmodel import select

from src.auth.models import Project, ProjectRole, User, UserRole
from src.mappings.constants import MAPPINGS_PROJECT_KEY

ADMIN = signed_identity_headers(email="admin@example.ru", name="Admin User")
VIEWER = signed_identity_headers(email="viewer@example.ru", name="Viewer User")


async def _add_user(session, email: str, name: str, *, active: bool | None = None) -> User:
    person = User(email=email, name=name)
    session.add(person)
    await session.flush()
    if active is None:
        return person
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

    await _add_user(db_session, "z.inactive@example.ru", "Зотова Зоя", active=False)
    await _add_user(db_session, "a.active@example.ru", "Антонов Андрей", active=True)
    await _add_user(db_session, "b.free@example.ru", "Борисов Борис")

    response = await client.get("/api/users/suggest", headers=ADMIN, params={"project": MAPPINGS_PROJECT_KEY, "q": ""})
    assert response.status_code == 200, response.text
    emails = [row["email"] for row in response.json()]
    assert "a.active@example.ru" not in emails  # already assigned
    assert "b.free@example.ru" in emails
    assert "z.inactive@example.ru" not in emails

    filtered = await client.get(
        "/api/users/suggest",
        headers=ADMIN,
        params={"project": MAPPINGS_PROJECT_KEY, "q": "зот"},
    )
    assert [row["email"] for row in filtered.json()] == []


async def test_suggestions_are_paged_and_tie_broken_by_email(client: AsyncClient, db_session) -> None:
    for index in range(3):
        await _add_user(db_session, f"same{index}@example.ru", "Одинаков ФИО")

    params = {"project": MAPPINGS_PROJECT_KEY, "q": ""}
    first = await client.get("/api/users/suggest", headers=ADMIN, params={**params, "limit": 2, "offset": 0})
    second = await client.get("/api/users/suggest", headers=ADMIN, params={**params, "limit": 2, "offset": 2})
    assert first.status_code == 200
    assert second.status_code == 200
    assert len(first.json()) == 2
    first_emails = {row["email"] for row in first.json()}
    assert not first_emails.intersection(row["email"] for row in second.json())

    whole = await client.get("/api/users/suggest", headers=ADMIN, params={**params, "limit": 50})
    tied = [row["email"] for row in whole.json() if row["fullname"] == "Одинаков ФИО"]
    assert tied == ["same0@example.ru", "same1@example.ru", "same2@example.ru"]
