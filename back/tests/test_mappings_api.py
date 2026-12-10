"""The «Мэппинги» main table: references, period rule, undo and read-only dictionaries."""

from io import BytesIO
from uuid import uuid4

from conftest import signed_identity_headers
from httpx2 import AsyncClient
from openpyxl import load_workbook
from sqlalchemy import text

ADMIN_HEADERS = signed_identity_headers(email="admin@example.ru", name="Admin User")
VIEWER_HEADERS = signed_identity_headers(email="viewer@example.ru", name="Viewer User")
SESSION = "mappings-test"

GROUP = "00000000-0000-0000-0000-000000000501"
GROUP_2 = "00000000-0000-0000-0000-000000000502"
PRODUCT = "00000000-0000-0000-0000-000000000701"
PRODUCT_2 = "00000000-0000-0000-0000-000000000703"
GROUP_ARCHIVED = "00000000-0000-0000-0000-000000000504"
UOM = "00000000-0000-0000-0000-000000000605"
UOM_ARCHIVED = "00000000-0000-0000-0000-000000000604"
ORG = "00000000-0000-0000-0000-000000000101"


def payload(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "userValue": "Аммиак / БСК",
        "productId": PRODUCT,
        "uomId": UOM,
        "orgId": ORG,
        "periodStart": "2026-01-01",
        "periodEnd": "2026-12-31",
    }
    values.update(overrides)
    return values


async def create(client: AsyncClient, **overrides: object) -> dict[str, object]:
    response = await client.post(
        "/api/mappings/rows",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
        json=payload(**overrides),
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_dictionaries_are_admin_only_and_external(client: AsyncClient) -> None:
    for path in ("product-groups", "nomenclature", "uom", "orgs"):
        forbidden = await client.get(f"/api/mappings/dictionaries/{path}", headers=VIEWER_HEADERS)
        assert forbidden.status_code == 403
        response = await client.get(f"/api/mappings/dictionaries/{path}", headers=ADMIN_HEADERS)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["source"] == "external"
        assert body["rows"], path
    groups = await client.get("/api/mappings/dictionaries/product-groups", headers=ADMIN_HEADERS)
    assert [row["name"] for row in groups.json()["rows"]] == [
        "Аммиак",
        "Карбамид",
        "Сода кальцинированная",
    ]
    rows_by_name = {row["name"]: row for row in groups.json()["rows"]}
    assert rows_by_name["Аммиак"]["parentId"] is None
    assert rows_by_name["Карбамид"]["parentId"] == GROUP
    uom = await client.get("/api/mappings/dictionaries/uom", headers=ADMIN_HEADERS)
    assert [row["shortname"] for row in uom.json()["rows"]] == ["кг", "м³", "т", "шт"]
    assert uom.json()["rows"][0]["code"] == "166"
    assert uom.json()["rows"][0]["fullname"] == "Килограмм"
    # Units are hierarchical: the derived unit carries the parent, the type is
    # derived from it, and the conversion factor comes from `conv_coeff`.
    uom_by_shortname = {row["shortname"]: row for row in uom.json()["rows"]}
    assert uom_by_shortname["кг"]["parentId"] == "00000000-0000-0000-0000-000000000601"
    assert uom_by_shortname["кг"]["itemType"] == "Производная"
    assert uom_by_shortname["кг"]["convCoeff"] == 0.001
    assert uom_by_shortname["т"]["parentId"] is None
    assert uom_by_shortname["т"]["itemType"] == "Эталонная"
    assert uom_by_shortname["т"]["convCoeff"] is None
    # Direct children only: т owns кг; the deleted unit is not counted at all.
    assert [row["childCount"] for row in uom.json()["rows"]] == [0, 0, 1, 0]
    assert uom_by_shortname["т"]["childCount"] == 1
    assert uom_by_shortname["м³"]["childCount"] == 0
    orgs = await client.get("/api/mappings/dictionaries/orgs", headers=ADMIN_HEADERS)
    by_prefix = {row["prefixRu"]: row for row in orgs.json()["rows"]}
    assert by_prefix["БСК"]["inn"] == "0000000000"
    assert by_prefix["БСК"]["prefixEn"] == "BSK"
    assert "createdAt" in by_prefix["БСК"]


async def test_nomenclature_mixes_groups_and_products_in_tree_order(client: AsyncClient) -> None:
    response = await client.get("/api/mappings/dictionaries/nomenclature", headers=ADMIN_HEADERS)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "external"
    rows = body["rows"]
    # «Сначала продукты, потом группы» applies at every level: the products of
    # Аммиак precede its nested group Карбамид.
    assert [(row["itemType"], row["name"]) for row in rows] == [
        ("Группа", "Аммиак"),
        ("Продукт", "Аммиак, т"),
        ("Продукт", "Аммиак, шт"),
        ("Группа", "Карбамид"),
        ("Продукт", "Карбамид, т"),
        ("Группа", "Сода кальцинированная"),
        ("Продукт", "Сода кальцинированная, т"),
    ]
    by_name = {row["name"]: row for row in rows}
    # «Уровень» is the nesting depth, used by the plain numeric column.
    assert by_name["Аммиак"]["level"] == 0
    assert by_name["Аммиак, т"]["level"] == 1
    assert by_name["Карбамид"]["level"] == 1
    assert by_name["Карбамид, т"]["level"] == 2
    assert by_name["Карбамид"]["parentId"] == GROUP
    assert by_name["Аммиак, шт"]["parentId"] == GROUP
    assert by_name["Аммиак, шт"]["uom"] == "шт"
    assert by_name["Сода кальцинированная"]["parentId"] is None
    assert by_name["Сода кальцинированная"]["uom"] is None
    # Direct children only: Аммиак has two products plus the nested Карбамид
    # group (= 3), not the grandchild product under that group. Leaves are 0.
    assert {row["name"]: row["childCount"] for row in rows} == {
        "Аммиак": 3,
        "Аммиак, т": 0,
        "Аммиак, шт": 0,
        "Карбамид": 1,
        "Карбамид, т": 0,
        "Сода кальцинированная": 1,
        "Сода кальцинированная, т": 0,
    }


async def test_fallback_dictionaries_derive_direct_child_counts(client: AsyncClient, monkeypatch) -> None:
    """The demo tree stores no counts: they are computed from parentId on read."""
    monkeypatch.setattr("src.mappings.dictionaries.MAPPINGS_SOURCE_SCHEMA", f"rc_test_dict_{uuid4().hex[:10]}")

    nomenclature = await client.get("/api/mappings/dictionaries/nomenclature", headers=ADMIN_HEADERS)
    assert nomenclature.status_code == 200, nomenclature.text
    body = nomenclature.json()
    assert body["source"] == "fallback"
    assert {row["name"]: row["childCount"] for row in body["rows"]} == {
        "Аммиак": 3,  # two products + the nested Аммиачная селитра group
        "Аммиак, т": 0,
        "Аммиак, шт": 0,
        "Аммиачная селитра": 1,
        "Аммиачная селитра, т": 0,
        "Карбамид": 1,
        "Карбамид, т": 0,
        "Фосфорные удобрения": 0,
        "Сода кальцинированная": 1,
        "Сода кальцинированная, т": 0,
    }

    uom = await client.get("/api/mappings/dictionaries/uom", headers=ADMIN_HEADERS)
    assert uom.status_code == 200, uom.text
    assert uom.json()["source"] == "fallback"
    assert [row["childCount"] for row in uom.json()["rows"]] == [0, 0, 0, 0, 0]


async def test_create_reads_dictionary_labels(client: AsyncClient) -> None:
    row = await create(client)
    assert row["userValue"] == "Аммиак / БСК"
    assert row["productName"] == "Аммиак, т (001-001)"
    assert row["uomShortname"] == "кг"
    assert row["orgPrefixRu"] == "БСК"
    assert row["periodStart"] == "2026-01-01"
    assert row["updatedBy"] == "Admin User"

    view = await client.get("/api/mappings/rows", headers=ADMIN_HEADERS)
    assert view.status_code == 200
    assert [item["id"] for item in view.json()["rows"]] == [row["id"]]


async def test_period_and_reference_validation(client: AsyncClient) -> None:
    invalid_period = await client.post(
        "/api/mappings/rows",
        headers=ADMIN_HEADERS,
        json=payload(periodEnd="2025-12-31"),
    )
    assert invalid_period.status_code == 400
    assert "периода" in invalid_period.json()["detail"]

    deleted_group = await client.post(
        "/api/mappings/rows",
        headers=ADMIN_HEADERS,
        json=payload(productId=GROUP_ARCHIVED),
    )
    assert deleted_group.status_code == 400

    deleted_uom = await client.post(
        "/api/mappings/rows",
        headers=ADMIN_HEADERS,
        json=payload(uomId=UOM_ARCHIVED),
    )
    assert deleted_uom.status_code == 400

    empty_value = await client.post("/api/mappings/rows", headers=ADMIN_HEADERS, json=payload(userValue="  "))
    assert empty_value.status_code == 400


async def test_cell_edit_validates_the_period_and_is_undoable(client: AsyncClient) -> None:
    row = await create(client)
    invalid = await client.patch(
        f"/api/mappings/rows/{row['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
        json={"field": "periodStart", "value": "2027-01-01"},
    )
    assert invalid.status_code == 400

    patched = await client.patch(
        f"/api/mappings/rows/{row['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
        json={"field": "productId", "value": PRODUCT_2},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["productName"] == "Карбамид, т (002-001)"

    state = await client.get("/api/mappings/rows/undo-state", headers=ADMIN_HEADERS, params={"session_id": SESSION})
    assert state.json()["canUndo"] is True
    undone = await client.post(
        "/api/mappings/rows/undo",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
        json={"section": "mappingsRows"},
    )
    assert undone.json()["applied"] is True
    view = await client.get("/api/mappings/rows", headers=ADMIN_HEADERS)
    assert view.json()["rows"][0]["productId"] == PRODUCT

    redone = await client.post(
        "/api/mappings/rows/redo",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
        json={"section": "mappingsRows"},
    )
    assert redone.json()["applied"] is True
    view = await client.get("/api/mappings/rows", headers=ADMIN_HEADERS)
    assert view.json()["rows"][0]["productId"] == PRODUCT_2


async def test_delete_removes_the_row(client: AsyncClient) -> None:
    row = await create(client)
    response = await client.delete(
        f"/api/mappings/rows/{row['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
    )
    assert response.status_code == 204
    again = await client.delete(
        f"/api/mappings/rows/{row['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
    )
    assert again.status_code == 404
    view = await client.get("/api/mappings/rows", headers=ADMIN_HEADERS)
    assert view.json()["rows"] == []


async def test_periods_must_not_even_touch_for_the_same_org(client: AsyncClient) -> None:
    first = await create(client, periodStart="2026-01-01", periodEnd="2026-06-01")
    touching = await client.post(
        "/api/mappings/rows",
        headers=ADMIN_HEADERS,
        json=payload(periodStart="2026-06-01", periodEnd="2026-12-31"),
    )
    assert touching.status_code == 400
    assert "пересека" in touching.json()["detail"]

    separate = await create(client, periodStart="2026-06-02", periodEnd="2026-12-31")
    assert separate["id"] != first["id"]
    # The business key is the ACTIVE, not the product group: another org may
    # use the same user value and dates.
    other_org = await create(
        client,
        periodStart="2026-01-01",
        periodEnd="2026-06-01",
        orgId="00000000-0000-0000-0000-000000000102",
    )
    assert other_org["orgId"] == "00000000-0000-0000-0000-000000000102"

    view = await client.get("/api/mappings/rows", headers=ADMIN_HEADERS)
    assert len(view.json()["rows"]) == 3

    # Editing an existing row to touch its neighbour is refused too.
    patched = await client.patch(
        f"/api/mappings/rows/{first['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
        json={"field": "periodEnd", "value": "2026-06-02"},
    )
    assert patched.status_code == 400


async def test_unit_must_belong_to_the_selected_group(client: AsyncClient) -> None:
    # GROUP (Аммиак) allows т and шт, but not м³.
    invalid = await client.post(
        "/api/mappings/rows",
        headers=ADMIN_HEADERS,
        json=payload(uomId="00000000-0000-0000-0000-000000000603"),
    )
    assert invalid.status_code == 400
    assert "единица" in invalid.json()["detail"]

    products = await client.get("/api/mappings/dictionaries/products", headers=ADMIN_HEADERS)
    assert products.status_code == 200, products.text
    assert products.json()["source"] == "external"
    assert (GROUP, "00000000-0000-0000-0000-000000000601") in {
        (row["productGroupId"], row["uomId"]) for row in products.json()["rows"]
    }
    options = await client.get("/api/mappings/dictionaries/allowed-units", headers=ADMIN_HEADERS)
    assert {"productId": PRODUCT, "uomId": UOM} in options.json()["rows"]
    assert {"productId": PRODUCT_2, "uomId": UOM} in options.json()["rows"]
    assert {"productId": "00000000-0000-0000-0000-000000000702", "uomId": UOM} not in options.json()["rows"]


async def test_unit_is_optional_and_non_uuid_pair_ids_do_not_crash(client: AsyncClient, monkeypatch) -> None:
    created = await create(client, uomId=None)
    assert created["uomId"] is None
    assert created["uomShortname"] == ""

    # Corporate dict ids need not be UUIDs; a bad pair is a 400, never a 500.
    from src.mappings import rows as mapping_rows
    from src.mappings.dictionaries import MappingsDictionaryRead, MappingsProductRowRead

    async def external(*_args: object, **_kwargs: object) -> MappingsDictionaryRead:
        return MappingsDictionaryRead(
            source="external",
            rows=[
                MappingsProductRowRead(
                    id="P-1", code="001", fullname="Продукт 1", productGroupId="GRP-1", uomId="UOM-1"
                )
            ],
        )

    monkeypatch.setattr(mapping_rows, "read_allowed_units", external)
    rejected = await client.post(
        "/api/mappings/rows",
        headers=ADMIN_HEADERS,
        json=payload(uomId=None, periodStart="2027-01-01", periodEnd="2027-12-31"),
    )
    assert rejected.status_code == 201  # no unit → nothing to validate
    invalid = await client.post(
        "/api/mappings/rows",
        headers=ADMIN_HEADERS,
        json=payload(periodStart="2028-01-01", periodEnd="2028-12-31"),
    )
    assert invalid.status_code == 400


async def test_missing_products_matrix_does_not_break_creation(client: AsyncClient, monkeypatch) -> None:
    """
    A stand without `dict.products` gets demo pairs with synthetic ids.

    The server must not try to parse them as UUIDs when a draft row is committed.
    """
    from src.mappings import rows as mapping_rows
    from src.mappings.dictionaries import MappingsDictionaryRead, MappingsProductRowRead

    async def fallback(*_args: object, **_kwargs: object) -> MappingsDictionaryRead:
        return MappingsDictionaryRead(
            source="fallback",
            rows=[
                MappingsProductRowRead(
                    id="fallback-product:1",
                    code="001",
                    fullname="Продукт 1",
                    productGroupId="fallback-group:1",
                    uomId="fallback-uom:1",
                )
            ],
        )

    monkeypatch.setattr(mapping_rows, "read_allowed_units", fallback)
    created = await create(client)
    assert created["productId"] == PRODUCT


async def test_users_are_admin_only_and_support_role_changes(client: AsyncClient) -> None:
    forbidden = await client.get("/api/mappings/users", headers=VIEWER_HEADERS)
    assert forbidden.status_code == 403

    created = await client.post(
        "/api/mappings/users",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
        json={"email": "mapping.member@example.ru", "fullname": "Тестовый участник", "role": "admin"},
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]
    # Every project's users tab exposes the last sign-in; a just-created user
    # has not signed in yet, so the value is present but null.
    assert "lastAuthenticatedAt" in created.json()

    blocked = await client.patch(
        f"/api/mappings/users/{user_id}",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
        json={"role": "blocked"},
    )
    assert blocked.status_code == 200, blocked.text
    assert blocked.json()["role"] == "blocked"
    # A blocked member is refused immediately, not after a reload.
    denied = await client.get(
        "/api/mappings/rows",
        headers=signed_identity_headers(email="mapping.member@example.ru", name="Blocked"),
    )
    assert denied.status_code == 403

    undone = await client.post(
        "/api/mappings/users/undo",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
        json={"section": "mappingsUsers"},
    )
    assert undone.status_code == 200, undone.text
    assert undone.json()["applied"] is True
    users = await client.get("/api/mappings/users", headers=ADMIN_HEADERS)
    assert next(item for item in users.json() if item["id"] == user_id)["role"] == "admin"

    # A user cannot revoke their own access.
    me = next(item for item in users.json() if item["email"] == "admin@example.ru")
    self_edit = await client.patch(
        f"/api/mappings/users/{me['id']}",
        headers=ADMIN_HEADERS,
        json={"role": "blocked"},
    )
    assert self_edit.status_code == 400
    self_name = await client.patch(
        f"/api/mappings/users/{me['id']}",
        headers=ADMIN_HEADERS,
        json={"fullname": "Другое имя"},
    )
    assert self_name.status_code == 400
    foreign_name = await client.patch(
        f"/api/mappings/users/{user_id}",
        headers=ADMIN_HEADERS,
        json={"fullname": "Другое имя"},
    )
    assert foreign_name.status_code == 400

    deleted = await client.delete(
        f"/api/mappings/users/{user_id}",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
    )
    assert deleted.status_code == 204
    users = await client.get("/api/mappings/users", headers=ADMIN_HEADERS)
    assert all(item["id"] != user_id for item in users.json())


async def test_export_accepts_only_the_section_columns(client: AsyncClient) -> None:
    row = await create(client)
    request = {
        "section": "mappingsRows",
        "headerPinned": True,
        "columns": [
            {"key": "userValue", "headerPath": ["Пользовательское значение"], "width": 30},
            {"key": "periodStart", "headerPath": ["Начало периода"], "width": 14},
        ],
        "rowIds": [row["id"]],
        "fileName": "mappings.xlsx",
    }
    response = await client.post("/api/mappings/export", headers=ADMIN_HEADERS, json=request)
    assert response.status_code == 200, response.text
    assert response.content[:2] == b"PK"
    unknown = await client.post(
        "/api/mappings/export",
        headers=ADMIN_HEADERS,
        json={**request, "columns": [{"key": "secret", "headerPath": ["x"], "width": 10}]},
    )
    assert unknown.status_code == 400


async def test_export_accepts_reference_keys_and_dict_sections(client: AsyncClient) -> None:
    cases = (
        (
            "mappingsRows",
            ["userValue", "productId", "uomId", "orgId", "periodStart", "periodEnd"],
        ),
        (
            "mappingsProducers",
            ["productId", "resellerId", "actualProducerId", "periodStart", "periodEnd"],
        ),
        (
            "mappingsProductGroups",
            ["level", "itemType", "code", "name", "uom", "childCount"],
        ),
        ("mappingsUom", ["itemType", "code", "shortname", "fullname", "convCoeff", "childCount"]),
        ("mappingsOrgs", ["prefixRu", "fullname", "inn", "createdAt"]),
    )
    for section, keys in cases:
        request = {
            "section": section,
            "headerPinned": True,
            "columns": [{"key": key, "headerPath": [key], "width": 20} for key in keys],
            "fileName": f"{section}.xlsx",
        }
        response = await client.post("/api/mappings/export", headers=ADMIN_HEADERS, json=request)
        assert response.status_code == 200, (section, response.text)
        assert response.content[:2] == b"PK"


async def test_export_writes_the_nomenclature_child_count(client: AsyncClient) -> None:
    """The new column needs no value mapping: the writer reads it by DTO key."""
    response = await client.post(
        "/api/mappings/export",
        headers=ADMIN_HEADERS,
        json={
            "section": "mappingsProductGroups",
            "headerPinned": True,
            "columns": [
                {"key": "name", "headerPath": ["Наименование"], "width": 30},
                {"key": "childCount", "headerPath": ["Число вложенных записей"], "width": 20},
            ],
            "fileName": "nomenclature.xlsx",
        },
    )
    assert response.status_code == 200, response.text
    sheet = load_workbook(BytesIO(response.content)).active
    values = {row[0].value: row[1].value for row in sheet.iter_rows(min_row=2)}
    assert values["Аммиак"] == 3
    assert values["Карбамид"] == 1
    assert values["Карбамид, т"] == 0


async def test_undo_rejects_restoring_an_overlapping_period(client: AsyncClient) -> None:
    first = await create(client)
    deleted = await client.delete(
        f"/api/mappings/rows/{first['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
    )
    assert deleted.status_code in {200, 204}, deleted.text
    replacement = await client.post(
        "/api/mappings/rows",
        headers=ADMIN_HEADERS,
        params={"session_id": "replacement"},
        json=payload(periodStart="2026-06-01", periodEnd="2027-01-01"),
    )
    assert replacement.status_code == 201, replacement.text

    undo = await client.post(
        "/api/mappings/rows/undo",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
        json={"section": "mappingsRows"},
    )
    assert undo.status_code == 200, undo.text
    assert undo.json()["applied"] is False
    rows = await client.get("/api/mappings/rows", headers=ADMIN_HEADERS)
    assert [row["id"] for row in rows.json()["rows"]] == [replacement.json()["id"]]


async def test_unit_union_and_packaging_projection_keep_zero(client: AsyncClient, db_session) -> None:
    await db_session.exec(text("UPDATE uom SET conv_coeff = 0 WHERE shortname = 'кг'"))
    await db_session.exec(
        text("UPDATE products SET uom_id = '00000000-0000-0000-0000-000000000603' WHERE code = '001-001'")
    )
    await db_session.exec(text("UPDATE uom SET conv_coeff = 0.125 WHERE shortname = 'м³'"))
    await db_session.exec(text("UPDATE packaging SET count = 12 WHERE code = 'BAG'"))

    options = await client.get("/api/mappings/dictionaries/allowed-units", headers=ADMIN_HEADERS)
    assert options.status_code == 200
    assert {row["uomId"] for row in options.json()["rows"] if row["productId"] == PRODUCT} == {
        UOM,
        "00000000-0000-0000-0000-000000000603",
    }
    nomenclature = await client.get("/api/mappings/dictionaries/nomenclature", headers=ADMIN_HEADERS)
    product = next(row for row in nomenclature.json()["rows"] if row["code"] == "001-001")
    assert product["uom"] == "м³"
    assert product["packaging"] == "Мешок"
    assert product["packagingUom"] == "кг"
    assert product["conversionCoeff"] == 0
    assert product["packagingCount"] == 12
    assert product["referenceQuantity"] == 0
    assert product["referenceUom"] == "т"
    response = await client.post(
        "/api/mappings/export",
        headers=ADMIN_HEADERS,
        json={
            "section": "mappingsProductGroups",
            "columns": [{"key": "conversionCoeff", "headerPath": ["Коэффициент"], "width": 20}],
            "rowIds": [product["id"]],
            "fileName": "nomenclature.xlsx",
        },
    )
    assert response.status_code == 200, response.text
    assert load_workbook(BytesIO(response.content)).active["A2"].value == 0

    await db_session.exec(
        text("UPDATE uom SET conv_coeff = 0.001 WHERE id = CAST(:unit AS uuid)"), params={"unit": UOM}
    )
    for count, expected in ((None, 0.001), (0, 0), (12, 0.012)):
        await db_session.exec(text("UPDATE packaging SET count = :count WHERE code = 'BAG'"), params={"count": count})
        result = await client.get("/api/mappings/dictionaries/nomenclature", headers=ADMIN_HEADERS)
        row = next(item for item in result.json()["rows"] if item["id"] == PRODUCT)
        assert row["referenceQuantity"] == expected


async def test_unpacked_product_reference_unit_uses_product_unit(client: AsyncClient, db_session) -> None:
    root = "00000000-0000-0000-0000-000000000601"
    child = "00000000-0000-0000-0000-000000000605"
    for unit_id, coefficient, expected in (
        (root, 1, "т"),
        (child, 0.001, "т"),
        (root, 0, "т"),
        (root, None, None),
        (child, None, None),
    ):
        await db_session.exec(
            text(
                "UPDATE products SET packaging_id = NULL, uom_id = CAST(:unit AS uuid) WHERE id = CAST(:product AS uuid)"
            ),
            params={"unit": unit_id, "product": PRODUCT},
        )
        await db_session.exec(
            text("UPDATE uom SET conv_coeff = :coefficient WHERE id = CAST(:unit AS uuid)"),
            params={"unit": unit_id, "coefficient": coefficient},
        )
        response = await client.get("/api/mappings/dictionaries/nomenclature", headers=ADMIN_HEADERS)
        assert response.status_code == 200
        product = next(row for row in response.json()["rows"] if row["id"] == PRODUCT)
        assert product["referenceUom"] == expected
        assert product["referenceQuantity"] == coefficient
