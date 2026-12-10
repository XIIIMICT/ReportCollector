"""Access scenario: project URLs, self-requested membership, admin activation.

The flow fixed in the spec:
1. The root URL never provisions anything: an unknown (or not-yet-activated)
   user gets an empty access list and no project links are created.
2. Opening a specific project's URL creates the user record (when missing)
   and a single inactive link to that project — the project admin sees the
   person in «Пользователи» and can grant access.
3. After the project admin enables is_active, the user gets access to
   exactly that project (other projects stay closed).
"""

import pytest
from conftest import signed_identity_headers
from sqlalchemy import update
from sqlmodel import col, select

from src.auth.constants import RAW_MATERIALS_PROJECT_KEY
from src.auth.models import ProjectRole, User, UserRole
from src.auth.service import activate_project_user, grant_project_assets, grant_project_role
from src.models import Project
from src.renovation.constants import RENOVATION_PROJECT_KEY
from src.renovation.models import RAsset, RBlock, RProjectRole, RUserRole

NEW_USER_EMAIL = "new_user@example.ru"
NEW_USER_SUB = "new-user-sub"
AUTH_HEADERS = {
    "email": NEW_USER_EMAIL,
    "preferred_username": "new_user",
    "subject": NEW_USER_SUB,
    "issuer": "http://keycloak:8080/realms/reportcollector",
    "email_verified": "true",
}


async def test_email_lookup_uses_normalized_exact_match(db_session, monkeypatch) -> None:
    """Normalization happens on input so the unique email index can be used."""
    from src.auth.service import get_user_by_email

    statements: list[str] = []
    real_exec = db_session.exec

    def spy(statement, *args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        statements.append(str(statement))
        return real_exec(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "exec", spy)
    user = await get_user_by_email(db_session, "ADMIN@EXAMPLE.RU")
    assert user is not None
    assert "lower(" not in "\n".join(statements).lower()


async def test_unknown_email_pays_the_same_argon2_cost(db_session, monkeypatch) -> None:
    """A missing user must not skip the deliberately expensive verify step."""
    from src.auth import service
    from src.auth.service import InvalidCredentialsError

    calls: list[str] = []

    async def spy(password: str, encoded: str) -> bool:
        calls.append(encoded)
        return False

    monkeypatch.setattr(service, "verify_password_async", spy)
    with pytest.raises(InvalidCredentialsError):
        await service.authenticate_local_user(db_session, "nobody@example.ru", "some-password")
    assert len(calls) == 1


async def test_root_does_not_provision_unknown_user(client, db_session) -> None:
    response = await client.get("/api/me", headers=signed_identity_headers(**AUTH_HEADERS))

    assert response.status_code == 200
    body = response.json()
    assert body["email"] == NEW_USER_EMAIL
    assert body["access"] == []

    # The root URL must not create the user or any project membership.
    user = (await db_session.exec(select(User).where(col(User.email) == NEW_USER_EMAIL))).one_or_none()
    assert user is None


async def test_me_is_read_only_for_existing_users(client, db_session) -> None:
    """GET /me must not UPDATE/COMMIT on every page load (B-AUTH-1)."""
    from sqlalchemy import event

    # First create the user through the real membership path (create=True).
    await client.post("/api/me/projects/raw_materials/request-access", headers=signed_identity_headers(**AUTH_HEADERS))
    user = (await db_session.exec(select(User).where(col(User.email) == NEW_USER_EMAIL))).one()
    stamped_at = user.last_authenticated_at
    updated_at = user.updated_at
    assert stamped_at is not None

    connection = (await db_session.connection()).sync_connection
    writes: list[str] = []

    def record(_conn: object, _cursor: object, sql: str, _params: object, _context: object, _many: bool) -> None:
        # The test fixture emits its own SAVEPOINT/RELEASE around each request;
        # those are not application writes. Only DML on app_users matters here.
        verb = sql.lstrip().upper()
        if verb.startswith(("UPDATE", "INSERT", "DELETE")) and "app_users" in sql.lower():
            writes.append(sql)

    event.listen(connection, "before_cursor_execute", record)
    try:
        for _ in range(2):
            response = await client.get("/api/me", headers=signed_identity_headers(**AUTH_HEADERS))
            assert response.status_code == 200
    finally:
        event.remove(connection, "before_cursor_execute", record)

    assert writes == [], "GET /me must not update the user row"
    await db_session.refresh(user)
    assert user.last_authenticated_at == stamped_at
    assert user.updated_at == updated_at


async def test_me_query_count_does_not_grow_with_project_memberships(client, db_session) -> None:
    from sqlalchemy import event

    from src.auth.service import grant_project_assets

    await client.post("/api/me/projects/raw_materials/request-access", headers=signed_identity_headers(**AUTH_HEADERS))
    user = (await db_session.exec(select(User).where(col(User.email) == NEW_USER_EMAIL))).one()
    await grant_project_assets(db_session, user.id, ["БСЗ"])
    connection = (await db_session.connection()).sync_connection
    statements = []

    def record(_conn: object, _cursor: object, sql: str, _params: object, _context: object, _many: bool) -> None:
        if sql.lstrip().upper().startswith("SELECT"):
            statements.append(sql)

    async def measure() -> tuple[int, list[dict[str, object]]]:
        statements.clear()
        event.listen(connection, "before_cursor_execute", record)
        try:
            response = await client.get("/api/me", headers=signed_identity_headers(**AUTH_HEADERS))
            assert response.status_code == 200
            return len(statements), response.json()["access"]
        finally:
            event.remove(connection, "before_cursor_execute", record)

    await grant_project_role(db_session, user.id, RAW_MATERIALS_PROJECT_KEY, ProjectRole.ADMIN)
    await activate_project_user(db_session, user.id, RAW_MATERIALS_PROJECT_KEY)
    # One asset-worker permission class in addition to the admin class.
    extra = Project(key="query-extra-0", name="Query count fixture")
    db_session.add(extra)
    await db_session.flush()
    db_session.add(UserRole(user_id=user.id, project_id=extra.id, role=ProjectRole.ASSET_WORKER, is_active=True))
    await db_session.commit()
    small_count, small = await measure()
    for index in range(1, 7):
        project = Project(key=f"query-extra-{index}", name="Query count fixture")
        db_session.add(project)
        await db_session.flush()
        db_session.add(
            UserRole(
                user_id=user.id,
                project_id=project.id,
                role=ProjectRole.ADMIN if index % 2 else ProjectRole.ASSET_WORKER,
                is_active=True,
            )
        )
    await db_session.commit()
    large_count, large = await measure()
    assert small_count > 0, "the listener must observe the actual /me SQL statements"
    assert large_count == small_count
    assert len(large) == len(small) + 6
    for access in large:
        roles = access["roles"]
        assets = access["assets"]
        assert isinstance(roles, list)
        assert isinstance(assets, list)
        assert len(assets) == (3 if "admin" in roles else 1)


async def test_project_url_provisions_inactive_membership(client, db_session) -> None:
    response = await client.post(
        "/api/me/projects/raw_materials/request-access",
        headers=signed_identity_headers(**AUTH_HEADERS),
    )
    assert response.status_code == 200
    assert response.json()["hasAccess"] is False

    user = (await db_session.exec(select(User).where(col(User.email) == NEW_USER_EMAIL))).one()
    assert user.oidc_sub == NEW_USER_SUB

    # Exactly one project link: inactive, awaiting the admin's activation.
    project = (await db_session.exec(select(Project).where(col(Project.key) == RAW_MATERIALS_PROJECT_KEY))).one()
    links = (await db_session.exec(select(UserRole).where(col(UserRole.user_id) == user.id))).all()
    assert len(links) == 1
    assert links[0].project_id == project.id
    assert links[0].is_active is False
    assert links[0].role == ProjectRole.BLOCKED


@pytest.mark.parametrize("project_key", ["raw_materials", "renovation", "logistics", "kppk", "mappings"])
async def test_existing_user_gets_blocked_membership_on_first_project_visit(client, db_session, project_key) -> None:
    user = User(email=NEW_USER_EMAIL)
    db_session.add(user)
    await db_session.commit()
    response = await client.post(
        f"/api/me/projects/{project_key}/request-access", headers=signed_identity_headers(**AUTH_HEADERS)
    )
    assert response.status_code == 200
    assert response.json()["hasAccess"] is False
    project = (await db_session.exec(select(Project).where(col(Project.key) == project_key))).one()
    link = (
        await db_session.exec(select(UserRole).where(UserRole.user_id == user.id, UserRole.project_id == project.id))
    ).one()
    assert link.role == ProjectRole.BLOCKED
    assert link.is_active is False


async def test_request_access_is_idempotent(client, db_session) -> None:
    for _ in range(2):
        response = await client.post(
            "/api/me/projects/raw_materials/request-access",
            headers=signed_identity_headers(**AUTH_HEADERS),
        )
        assert response.status_code == 200
        assert response.json()["hasAccess"] is False

    user = (await db_session.exec(select(User).where(col(User.email) == NEW_USER_EMAIL))).one()
    links = (await db_session.exec(select(UserRole).where(col(UserRole.user_id) == user.id))).all()
    assert len(links) == 1


async def test_worker_without_assets_has_no_effective_access(client, db_session) -> None:
    headers = signed_identity_headers(**AUTH_HEADERS)
    await client.post("/api/me/projects/raw_materials/request-access", headers=headers)
    user = (await db_session.exec(select(User).where(col(User.email) == NEW_USER_EMAIL))).one()
    await grant_project_role(db_session, user.id, RAW_MATERIALS_PROJECT_KEY, ProjectRole.ASSET_WORKER)
    await activate_project_user(db_session, user.id, RAW_MATERIALS_PROJECT_KEY)
    assert (await client.post("/api/me/projects/raw_materials/request-access", headers=headers)).json()[
        "hasAccess"
    ] is False
    assert (await client.get("/api/me", headers=headers)).json()["access"] == []
    await grant_project_assets(db_session, user.id, ["БСЗ"])
    assert (await client.post("/api/me/projects/raw_materials/request-access", headers=headers)).json()[
        "hasAccess"
    ] is True


async def test_request_access_unknown_project_404(client) -> None:
    response = await client.post(
        "/api/me/projects/nope/request-access",
        headers=signed_identity_headers(**AUTH_HEADERS),
    )
    assert response.status_code == 404


async def test_renovation_request_access_creates_renovation_link(client, db_session) -> None:
    project = (await db_session.exec(select(Project).where(col(Project.key) == RENOVATION_PROJECT_KEY))).one()

    response = await client.post(
        "/api/me/projects/renovation/request-access",
        headers=signed_identity_headers(**AUTH_HEADERS),
    )
    assert response.status_code == 200
    assert response.json()["hasAccess"] is False

    user = (await db_session.exec(select(User).where(col(User.email) == NEW_USER_EMAIL))).one()
    # The renovation «Пользователи» dictionary lists users by r_user_roles:
    # the self-request creates that link too (inactive, block unset).
    r_links = (await db_session.exec(select(RUserRole).where(col(RUserRole.user_id) == user.id))).all()
    assert len(r_links) == 1
    assert r_links[0].project_id == project.id
    assert r_links[0].is_active is False
    assert r_links[0].role.value == "blocked"
    assert r_links[0].block is None


async def test_inactive_user_has_no_project_access(client) -> None:
    await client.post(
        "/api/me/projects/raw_materials/request-access",
        headers=signed_identity_headers(**AUTH_HEADERS),
    )

    response = await client.get("/api/me", headers=signed_identity_headers(**AUTH_HEADERS))
    assert response.status_code == 200
    assert response.json()["access"] == []


async def test_admin_role_sees_all_assets(client, db_session) -> None:
    await client.post(
        "/api/me/projects/raw_materials/request-access",
        headers=signed_identity_headers(**AUTH_HEADERS),
    )
    user = (await db_session.exec(select(User).where(col(User.email) == NEW_USER_EMAIL))).one()

    await grant_project_role(db_session, user.id, RAW_MATERIALS_PROJECT_KEY, ProjectRole.ADMIN)
    await activate_project_user(db_session, user.id, RAW_MATERIALS_PROJECT_KEY)

    response = await client.get("/api/me", headers=signed_identity_headers(**AUTH_HEADERS))
    assert response.status_code == 200
    body = response.json()
    project_access = next(a for a in body["access"] if a["key"] == RAW_MATERIALS_PROJECT_KEY)
    assert project_access["roles"] == [ProjectRole.ADMIN.value]
    assert project_access["assets"] == [
        {"name": "БСЗ"},
        {"name": "ВОС"},
        {"name": "СНХЗ"},
    ]


async def test_asset_worker_sees_only_bound_assets(client, db_session) -> None:
    await client.post(
        "/api/me/projects/raw_materials/request-access",
        headers=signed_identity_headers(**AUTH_HEADERS),
    )
    user = (await db_session.exec(select(User).where(col(User.email) == NEW_USER_EMAIL))).one()

    await grant_project_role(db_session, user.id, RAW_MATERIALS_PROJECT_KEY, ProjectRole.ASSET_WORKER)
    await activate_project_user(db_session, user.id, RAW_MATERIALS_PROJECT_KEY)
    from src.auth.service import grant_project_assets

    await grant_project_assets(db_session, user.id, ["СНХЗ", "БСЗ"])

    body = (await client.get("/api/me", headers=signed_identity_headers(**AUTH_HEADERS))).json()
    project_access = next(a for a in body["access"] if a["key"] == RAW_MATERIALS_PROJECT_KEY)
    assert project_access["roles"] == [ProjectRole.ASSET_WORKER.value]
    assert project_access["assets"] == [
        {"name": "БСЗ"},
        {"name": "СНХЗ"},
    ]


async def test_seed_admin_is_active_with_admin_role(client) -> None:
    headers = {
        "email": "admin@example.ru",
        "preferred_username": "admin",
        "subject": "admin-sub",
        "email_verified": "true",
    }
    response = await client.get("/api/me", headers=signed_identity_headers(**headers))

    assert response.status_code == 200
    body = response.json()
    project_access = next(a for a in body["access"] if a["key"] == RAW_MATERIALS_PROJECT_KEY)
    assert project_access["roles"] == [ProjectRole.ADMIN.value]


async def test_invalid_signature_is_rejected(client) -> None:
    headers = signed_identity_headers(**AUTH_HEADERS)
    headers["X-ReportCollector-Identity-Signature"] = "deadbeef"

    response = await client.get("/api/me", headers=headers)
    assert response.status_code == 401


async def test_deleted_user_is_blocked(client, db_session) -> None:
    await client.post(
        "/api/me/projects/raw_materials/request-access",
        headers=signed_identity_headers(**AUTH_HEADERS),
    )
    user = (await db_session.exec(select(User).where(col(User.email) == NEW_USER_EMAIL))).one()
    await db_session.exec(update(User).where(col(User.id) == user.id).values(is_deleted=True))
    await db_session.commit()

    response = await client.get("/api/me", headers=signed_identity_headers(**AUTH_HEADERS))
    assert response.status_code == 403


async def test_renovation_grant_makes_project_usable(client, db_session) -> None:
    """Enabling a renovation dictionary user unlocks the renovation workspace.

    The reported bug: a «Сырьё» member opened the renovation URL (inactive links
    were created), the admin then granted them access in the renovation
    «Пользователи» dictionary — but only the r_user_roles row changed. Access to
    /api/me is gated on the cross-project auth UserRole link, which stayed
    inactive, so the user kept only «Сырьё» and the root URL redirected there.
    """
    admin_headers = signed_identity_headers(
        email="admin@example.ru",
        preferred_username="admin",
        subject="admin-sub",
        email_verified="true",
    )

    # 1. The user is already an active «Сырьё» member.
    await client.post(
        "/api/me/projects/raw_materials/request-access",
        headers=signed_identity_headers(**AUTH_HEADERS),
    )
    user = (await db_session.exec(select(User).where(col(User.email) == NEW_USER_EMAIL))).one()
    await grant_project_role(db_session, user.id, RAW_MATERIALS_PROJECT_KEY, ProjectRole.ASSET_WORKER)
    await activate_project_user(db_session, user.id, RAW_MATERIALS_PROJECT_KEY)
    await grant_project_assets(db_session, user.id, ["БСЗ"])

    # 2. The same user opens the renovation URL -> renovation links are inactive.
    open_resp = await client.post(
        "/api/me/projects/renovation/request-access",
        headers=signed_identity_headers(**AUTH_HEADERS),
    )
    assert open_resp.status_code == 200
    assert open_resp.json()["hasAccess"] is False

    before = (await client.get("/api/me", headers=signed_identity_headers(**AUTH_HEADERS))).json()
    assert {project["key"] for project in before["access"]} == {RAW_MATERIALS_PROJECT_KEY}

    # 3. An active worker without a grant remains effectively blocked.
    renovation = (await db_session.exec(select(Project).where(col(Project.key) == RENOVATION_PROJECT_KEY))).one()
    r_link = (await db_session.exec(select(RUserRole).where(RUserRole.user_id == user.id))).one()
    link = (
        await db_session.exec(select(UserRole).where(UserRole.user_id == user.id, UserRole.project_id == renovation.id))
    ).one()
    r_link.role, r_link.block, r_link.is_active = RProjectRole.ASSET_WORKER, RBlock.TECH, True
    link.role, link.is_active = ProjectRole.ASSET_WORKER, True
    db_session.add(r_link)
    db_session.add(link)
    await db_session.commit()
    no_access = await client.post(
        "/api/me/projects/renovation/request-access", headers=signed_identity_headers(**AUTH_HEADERS)
    )
    assert no_access.json()["hasAccess"] is False

    # Granting an asset makes the membership usable.
    asset = (await db_session.exec(select(RAsset).order_by(RAsset.name))).first()
    assert asset is not None
    patch = await client.patch(
        f"/api/renovation/dictionary/users/{user.id}",
        headers=admin_headers,
        params={"session_id": "grant-test"},
        json={"role": "asset_worker", "block": "tech", "isActive": True, "assetNames": [asset.name]},
    )
    assert patch.status_code == 200
    assert patch.json()["isActive"] is True

    # 4. The user now has usable renovation access (and kept «Сырьё»).
    after = (await client.get("/api/me", headers=signed_identity_headers(**AUTH_HEADERS))).json()
    keys = {project["key"] for project in after["access"]}
    assert RENOVATION_PROJECT_KEY in keys
    assert RAW_MATERIALS_PROJECT_KEY in keys

    # 5. Revoking it removes renovation from the usable access again.
    revoke = await client.patch(
        f"/api/renovation/dictionary/users/{user.id}",
        headers=admin_headers,
        params={"session_id": "revoke-test"},
        json={"isActive": False},
    )
    assert revoke.status_code == 200
    revoked = (await client.get("/api/me", headers=signed_identity_headers(**AUTH_HEADERS))).json()
    assert {project["key"] for project in revoked["access"]} == {RAW_MATERIALS_PROJECT_KEY}
