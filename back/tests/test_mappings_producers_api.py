"""The second «Мэппинги» table: product → seller → real producer."""

from conftest import signed_identity_headers
from httpx2 import AsyncClient

ADMIN_HEADERS = signed_identity_headers(email="admin@example.ru", name="Admin User")
VIEWER_HEADERS = signed_identity_headers(email="viewer@example.ru", name="Viewer User")
SESSION = "mappings-producers-test"

PRODUCT = "00000000-0000-0000-0000-000000000701"
PRODUCT_2 = "00000000-0000-0000-0000-000000000703"
RESELLER = "00000000-0000-0000-0000-000000000101"
PRODUCER = "00000000-0000-0000-0000-000000000102"
SELLER_2 = "00000000-0000-0000-0000-000000000105"


def payload(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "productId": PRODUCT,
        "resellerId": RESELLER,
        "actualProducerId": PRODUCER,
        "periodStart": "2026-01-01",
        "periodEnd": "2026-12-31",
    }
    values.update(overrides)
    return values


async def create(client: AsyncClient, **overrides: object) -> dict[str, object]:
    response = await client.post(
        "/api/mappings/producer-rows",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
        json=payload(**overrides),
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_producer_rows_are_admin_only_and_resolve_labels(client: AsyncClient) -> None:
    forbidden = await client.get("/api/mappings/producer-rows", headers=VIEWER_HEADERS)
    assert forbidden.status_code == 403

    row = await create(client)
    assert row["productName"] == "Аммиак, т (001-001)"
    assert row["resellerPrefixRu"] == "БСК"
    assert row["actualProducerPrefixRu"] == "Сода"

    view = await client.get("/api/mappings/producer-rows", headers=ADMIN_HEADERS)
    assert view.status_code == 200
    assert [item["id"] for item in view.json()["rows"]] == [row["id"]]


async def test_seller_and_producer_must_differ(client: AsyncClient) -> None:
    rejected = await client.post(
        "/api/mappings/producer-rows",
        headers=ADMIN_HEADERS,
        json=payload(actualProducerId=RESELLER),
    )
    assert rejected.status_code == 400
    assert "разными" in rejected.json()["detail"]

    # A later cell edit may not make them equal either.
    row = await create(client)
    edited = await client.patch(
        f"/api/mappings/producer-rows/{row['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
        json={"field": "actualProducerId", "value": RESELLER},
    )
    assert edited.status_code == 400


async def test_periods_may_not_overlap_or_touch_for_product_and_producer(client: AsyncClient) -> None:
    await create(client)
    for start, end in (
        ("2026-06-01", "2027-06-01"),  # overlap
        ("2026-12-31", "2027-06-01"),  # touches the existing end
        ("2025-01-01", "2026-01-01"),  # touches the existing start
    ):
        rejected = await client.post(
            "/api/mappings/producer-rows",
            headers=ADMIN_HEADERS,
            json=payload(periodStart=start, periodEnd=end),
        )
        assert rejected.status_code == 400, rejected.text

    # Another product OR another producer has its own period line.
    assert (await create(client, productId=PRODUCT_2))["productId"] == PRODUCT_2
    assert (await create(client, resellerId=PRODUCER, actualProducerId=RESELLER))["actualProducerId"] == RESELLER


async def test_cell_edit_undo_redo_and_delete(client: AsyncClient) -> None:
    row = await create(client)
    edited = await client.patch(
        f"/api/mappings/producer-rows/{row['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
        json={"field": "resellerId", "value": SELLER_2},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["resellerPrefixRu"] == "МИНУДОБР"

    state = await client.get(
        "/api/mappings/rows/undo-state",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION, "section": "mappingsProducers"},
    )
    assert state.json()["canUndo"] is True

    undone = await client.post(
        "/api/mappings/rows/undo",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
        json={"section": "mappingsProducers"},
    )
    assert undone.status_code == 200, undone.text
    assert undone.json()["applied"] is True
    after_undo = await client.get("/api/mappings/producer-rows", headers=ADMIN_HEADERS)
    assert after_undo.json()["rows"][0]["resellerPrefixRu"] == "БСК"

    redone = await client.post(
        "/api/mappings/rows/redo",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
        json={"section": "mappingsProducers"},
    )
    assert redone.json()["applied"] is True

    deleted = await client.delete(
        f"/api/mappings/producer-rows/{row['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
    )
    assert deleted.status_code == 204
    assert (await client.get("/api/mappings/producer-rows", headers=ADMIN_HEADERS)).json()["rows"] == []


async def test_undo_rejects_restoring_an_overlapping_period(client: AsyncClient) -> None:
    first = await create(client)
    deleted = await client.delete(
        f"/api/mappings/producer-rows/{first['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
    )
    assert deleted.status_code in {200, 204}, deleted.text
    replacement = await client.post(
        "/api/mappings/producer-rows",
        headers=ADMIN_HEADERS,
        params={"session_id": "replacement"},
        json=payload(periodStart="2026-06-01", periodEnd="2027-01-01"),
    )
    assert replacement.status_code == 201, replacement.text

    undo = await client.post(
        "/api/mappings/rows/undo",
        headers=ADMIN_HEADERS,
        params={"session_id": SESSION},
        json={"section": "mappingsProducers"},
    )
    assert undo.status_code == 200, undo.text
    assert undo.json()["applied"] is False
    rows = await client.get("/api/mappings/producer-rows", headers=ADMIN_HEADERS)
    assert [row["id"] for row in rows.json()["rows"]] == [replacement.json()["id"]]
