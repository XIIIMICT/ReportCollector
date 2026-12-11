"""The «Ставки» main table: validation, computed columns and undo."""

import asyncio
from datetime import date
from typing import Any
from uuid import UUID

import pytest
from conftest import signed_identity_headers
from httpx2 import AsyncClient, Response
from sqlalchemy import text

ADMIN_HEADERS = signed_identity_headers(email="admin@example.ru", name="Admin User")
VIEWER_HEADERS = signed_identity_headers(email="viewer@example.ru", name="Viewer User")

ORG = "00000000-0000-0000-0000-000000000101"
COUNTRY_RU = "00000000-0000-0000-0000-000000000201"
COUNTRY_BY = "00000000-0000-0000-0000-000000000202"
COUNTRY_DE = "00000000-0000-0000-0000-000000000203"
COUNTRY_ARCHIVED = "00000000-0000-0000-0000-000000000204"
TRANSPORT_AUTO = "00000000-0000-0000-0000-000000000301"
TRANSPORT_RAIL = "00000000-0000-0000-0000-000000000302"
TRANSPORT_SEA = "00000000-0000-0000-0000-000000000303"
VEHICLE_TENT = "00000000-0000-0000-0000-000000000401"
VEHICLE_GONDOLA = "00000000-0000-0000-0000-000000000403"
GROUP_AMMIAK = "00000000-0000-0000-0000-000000000501"
GROUP_SODA = "00000000-0000-0000-0000-000000000503"
GROUP_ARCHIVED = "00000000-0000-0000-0000-000000000504"
ROUTEPOINT_A = "00000000-0000-0000-0000-000000000931"
ROUTEPOINT_B = "00000000-0000-0000-0000-000000000932"
ROUTEPOINT_ARCHIVED = "00000000-0000-0000-0000-000000000934"
PERIOD = "2026-11-01"


ROUTE_KEYS = frozenset(
    {
        "periodDate",
        "assetId",
        "productGroupId",
        "countryFromId",
        "countryToId",
        "originPointId",
        "destinationPointId",
        "transportTypeId",
        "vehicleTypeId",
        "loadingTons",
        "priceKind",
    }
)


def payload(**overrides: object) -> dict[str, object]:
    """Only the route half — cost cells are filled later, per period."""
    values: dict[str, object] = {
        "periodDate": PERIOD,
        "assetId": ORG,
        "productGroupId": GROUP_AMMIAK,
        "originPointId": ROUTEPOINT_A,
        "destinationPointId": ROUTEPOINT_B,
        "transportTypeId": TRANSPORT_AUTO,
        "vehicleTypeId": VEHICLE_TENT,
        "loadingTons": 10.5,
        "priceKind": "INDICATIVE",
    }
    values.update({key: value for key, value in overrides.items() if key in ROUTE_KEYS})
    return values


async def create(client: AsyncClient, **overrides: object) -> dict[str, Any]:
    """Create the immutable route and its initial costs."""
    response = await client.post(
        "/api/logistics/rates",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
        json={**payload(**overrides), **overrides},
    )
    assert response.status_code == 201, response.text
    row_id = str(response.json()["id"])
    period = str(overrides.get("periodDate", PERIOD))
    view = await client.get(
        "/api/logistics/rates",
        headers=ADMIN_HEADERS,
        params={"month": int(period[5:7]), "year": int(period[:4])},
    )
    return next(item for item in view.json()["rows"] if item["id"] == row_id)


async def test_rates_are_admin_only(client: AsyncClient) -> None:
    response = await client.get("/api/logistics/rates", headers=VIEWER_HEADERS, params={"month": 11, "year": 2026})
    assert response.status_code == 403


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("2026-11-02", "2026-12-01"),
        ("2026-12-01", "2026-11-01"),
        ("2026-02-30", "2026-03-01"),
        ("2026-1-01", "2026-03-01"),
    ],
)
async def test_report_rejects_invalid_ranges(client: AsyncClient, start: str, end: str) -> None:
    response = await client.get(
        "/api/logistics/rates/report", headers=ADMIN_HEADERS, params={"start": start, "end": end}
    )
    assert response.status_code == 422


async def test_report_includes_all_months_and_routes_without_fx(client: AsyncClient, monkeypatch) -> None:
    row = await create(client, freightRateRub=10)
    empty = await create(client)

    async def no_fx(*args: object, **kwargs: object) -> None:
        message = "report must not read currency rates"
        raise AssertionError(message)

    monkeypatch.setattr("src.logistics.router.read_usd_rates", no_fx)
    response = await client.get(
        "/api/logistics/rates/report",
        headers=ADMIN_HEADERS,
        params={"start": "2026-10-01", "end": "2027-01-01"},
    )
    assert response.status_code == 200, response.text
    periods = response.json()["periods"]
    assert [period["periodDate"] for period in periods] == ["2026-10-01", "2026-11-01", "2026-12-01", "2027-01-01"]
    assert periods[0]["rows"] == []
    assert all([item["id"] for item in period["rows"]] == [row["id"]] for period in periods[1:])
    assert all(item["id"] != empty["id"] for period in periods for item in period["rows"])
    assert periods[-1]["rows"][0]["freightRateRub"] is None
    denied = await client.get(
        "/api/logistics/rates/report", headers=VIEWER_HEADERS, params={"start": PERIOD, "end": PERIOD}
    )
    assert denied.status_code == 403


async def test_report_only_includes_costs_in_range_and_visible_routes(client: AsyncClient, db_session) -> None:
    old_cost = await create(client, freightRateRub=10)
    in_range = await create(client, freightRateRub=20)
    await db_session.execute(
        text("UPDATE l_delivery_costs SET period_date='2026-10-01' WHERE route_id=:route"),
        {"route": UUID(old_cost["id"])},
    )
    response = await client.get(
        "/api/logistics/rates/report",
        headers=ADMIN_HEADERS,
        params={"start": "2026-11-01", "end": "2026-12-01"},
    )
    assert response.status_code == 200, response.text
    assert [[row["id"] for row in period["rows"]] for period in response.json()["periods"]] == [
        [in_range["id"]],
        [in_range["id"]],
    ]
    await db_session.execute(
        text("UPDATE l_delivery_costs SET period_date='2026-12-01' WHERE route_id=:route"),
        {"route": UUID(old_cost["id"])},
    )
    response = await client.get(
        "/api/logistics/rates/report",
        headers=ADMIN_HEADERS,
        params={"start": "2026-11-01", "end": "2026-12-01"},
    )
    assert response.status_code == 200
    assert {row["id"] for row in response.json()["periods"][-1]["rows"]} == {old_cost["id"], in_range["id"]}


async def test_report_export_rejects_columns_outside_range_and_ambiguous_range(client: AsyncClient) -> None:
    request = {
        "section": "logisticsRates",
        "start": "2026-11-01",
        "end": "2026-12-01",
        "fileName": "report.xlsx",
        "columns": [{"key": "report_2027_01_freightRateRub", "headerPath": ["Invalid"]}],
    }
    response = await client.post("/api/logistics/export", headers=ADMIN_HEADERS, json=request)
    assert response.status_code == 400
    request["columns"] = [{"key": "periodDate", "headerPath": ["Period"]}]
    response = await client.post("/api/logistics/export", headers=ADMIN_HEADERS, json={**request, "month": 11})
    assert response.status_code == 400


async def test_create_reads_computed_columns(client: AsyncClient) -> None:
    row = await create(client, freightRateRub=100.0, pprRateRub=200.0, deliveryRateRub=300.0)
    assert row["assetName"] == "БСК"
    assert row["countryFromName"] == "Россия"
    assert row["transportTypeName"] == "Автомобильный"
    assert row["vehicleTypeName"] == "Тент"
    assert row["direction"] == "РФ"
    assert row["productGroupId"] == GROUP_AMMIAK
    assert row["productGroupName"] == "Аммиак (001)"
    assert row["dangerous"] is False
    assert row["etsng"] == "2111"
    assert row["freightRateRub"] == 100.0
    # The dollar cells are derived from the entered rubles on create and
    # persisted alongside them ( migration 0044 ).
    assert row["freightRateUsd"] == 1.19
    assert row["pprRateUsd"] == 2.38
    assert row["deliveryRateUsd"] == 3.58
    assert row["netRateRub"] == 600.0
    assert row["netRateUsd"] == 7.15

    view = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    assert view.status_code == 200
    body = view.json()
    assert body["usdRate"] == 83.9
    assert [item["id"] for item in body["rows"]] == [row["id"]]


async def test_rate_route_points_are_references_and_must_differ(client: AsyncClient) -> None:
    row = await create(client, originPointId=ROUTEPOINT_A, destinationPointId=ROUTEPOINT_B)
    assert row["originPointId"] == ROUTEPOINT_A
    assert row["originPoint"] == "Москва, станция (770000)"
    assert row["destinationPointId"] == ROUTEPOINT_B
    assert row["destinationPoint"] == "Санкт-Петербург, порт (780000)"

    refused = await client.post(
        "/api/logistics/rates",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
        json=payload(originPointId=ROUTEPOINT_A, destinationPointId=ROUTEPOINT_A),
    )
    assert refused.status_code == 400
    assert "различаться" in refused.json()["detail"]

    # Route fields are read-only after creation: the route is global and an
    # edit in one period would rewrite every later period's history.
    for period in (PERIOD, "2026-12-01"):
        refused = await client.patch(
            f"/api/logistics/rates/{row['id']}",
            headers=ADMIN_HEADERS,
            json={"periodDate": period, "field": "originPointId", "value": ROUTEPOINT_B},
        )
        assert refused.status_code == 400


async def test_direction_comes_from_routepoint_countries(client: AsyncClient, db_session) -> None:
    await db_session.execute(
        text("UPDATE routepoints SET country_id = :country WHERE id = :point"),
        {"country": COUNTRY_DE, "point": ROUTEPOINT_B},
    )
    row = await create(client, countryFromId=COUNTRY_BY, countryToId=COUNTRY_RU)
    assert row["countryFromId"] == COUNTRY_RU
    assert row["countryToId"] == COUNTRY_DE
    assert row["direction"] == "ДЗ"


async def test_product_group_drives_hazard_and_etsng(client: AsyncClient) -> None:
    row = await create(client, productGroupId=GROUP_SODA)
    assert row["productGroupName"] == "Сода кальцинированная (003)"
    assert row["dangerous"] is True
    assert row["etsng"] == "2113"
    cleared = await create(client, productGroupId=None)
    assert cleared["productGroupId"] is None
    assert cleared["dangerous"] is False
    assert cleared["etsng"] == ""
    # The group is part of the route: a later edit is refused.
    refused = await client.patch(
        f"/api/logistics/rates/{row['id']}",
        headers=ADMIN_HEADERS,
        json={"periodDate": PERIOD, "field": "productGroupId", "value": GROUP_AMMIAK},
    )
    assert refused.status_code == 400


async def test_vehicle_type_depends_on_the_transport_type(client: AsyncClient) -> None:
    # Rail has its own vehicle set: a tent is not a valid rail vehicle.
    wrong = await client.post(
        "/api/logistics/rates",
        headers=ADMIN_HEADERS,
        json=payload(transportTypeId=TRANSPORT_RAIL, vehicleTypeId=VEHICLE_TENT),
    )
    assert wrong.status_code == 400
    allowed = await create(client, transportTypeId=TRANSPORT_RAIL, vehicleTypeId=VEHICLE_GONDOLA)
    assert allowed["vehicleTypeName"] == "Полувагон"
    # Route fields cannot be changed later, in any period.
    refused = await client.patch(
        f"/api/logistics/rates/{allowed['id']}",
        headers=ADMIN_HEADERS,
        json={"periodDate": PERIOD, "field": "transportTypeId", "value": TRANSPORT_AUTO},
    )
    assert refused.status_code == 400


async def test_a_transport_without_mappings_keeps_vehicle_null(client: AsyncClient) -> None:
    row = await create(client, transportTypeId=TRANSPORT_SEA, vehicleTypeId=None)
    assert row["vehicleTypeId"] is None
    assert row["vehicleTypeName"] == ""
    invalid = await client.post(
        "/api/logistics/rates",
        headers=ADMIN_HEADERS,
        json=payload(transportTypeId=TRANSPORT_SEA, vehicleTypeId=VEHICLE_TENT),
    )
    assert invalid.status_code == 400


async def test_negative_or_precise_numbers_are_rejected(client: AsyncClient) -> None:
    # Loading belongs to the route and is validated by the create DTO.
    for field, value in (("loadingTons", -1), ("loadingTons", 1.234)):
        response = await client.post(
            "/api/logistics/rates",
            headers=ADMIN_HEADERS,
            json=payload(**{field: value}),
        )
        assert response.status_code == 422, (field, value, response.text)
    for field, value in (("freightRateRub", -0.01), ("pprRateRub", 1.234)):
        response = await client.post("/api/logistics/rates", headers=ADMIN_HEADERS, json={**payload(), field: value})
        assert response.status_code == 422, (field, value, response.text)


async def test_archived_references_are_rejected_and_shown_deleted(client: AsyncClient, db_session) -> None:
    rejected = await client.post(
        "/api/logistics/rates",
        headers=ADMIN_HEADERS,
        json=payload(originPointId=ROUTEPOINT_ARCHIVED),
    )
    assert rejected.status_code == 400
    group_rejected = await client.post(
        "/api/logistics/rates",
        headers=ADMIN_HEADERS,
        json=payload(productGroupId=GROUP_ARCHIVED),
    )
    assert group_rejected.status_code == 400

    row = await create(client, destinationPointId="00000000-0000-0000-0000-000000000933")
    await db_session.execute(
        text("UPDATE countries SET deleted_at = now() WHERE id = :id"),
        {"id": COUNTRY_BY},
    )
    view = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    assert view.status_code == 200
    shown = next(item for item in view.json()["rows"] if item["id"] == row["id"])
    assert shown["countryToName"] == "УДАЛЕНО: Беларусь"

    # A group soft-deleted AFTER the row was created keeps its value (FK stays
    # valid) and its label is marked — like every other rate reference.
    await db_session.execute(
        text("UPDATE product_groups SET deleted_at = now() WHERE id = :id"),
        {"id": GROUP_AMMIAK},
    )
    shown = next(
        item
        for item in (
            await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
        ).json()["rows"]
        if item["id"] == row["id"]
    )
    assert shown["productGroupName"] == "УДАЛЕНО: Аммиак (001)"


async def test_missing_dict_schema_is_a_readable_503(client: AsyncClient, monkeypatch) -> None:
    """Without the corporate schema the form says so instead of crashing on SQL."""
    monkeypatch.setattr("src.logistics.rates.LOGISTICS_SOURCE_SCHEMA", "rc_absent_dict")
    response = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    assert response.status_code == 503
    assert "LOGISTICS_DICT_SCHEMA" in response.json()["detail"]


async def test_delete_removes_the_row_and_is_undoable(client: AsyncClient) -> None:
    row = await create(client)
    other = await create(client, countryToId=COUNTRY_BY)
    deleted = await client.delete(
        f"/api/logistics/rates/{row['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
    )
    assert deleted.status_code == 204, deleted.text
    view = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    assert [item["id"] for item in view.json()["rows"]] == [other["id"]]

    again = await client.delete(
        f"/api/logistics/rates/{row['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
    )
    assert again.status_code == 404

    undone = await client.post(
        "/api/logistics/rates/undo",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
        json={"section": "logisticsRates", "reportMonth": PERIOD},
    )
    assert undone.json()["applied"] is True
    view = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    assert [item["id"] for item in view.json()["rows"]] == [row["id"], other["id"]]


async def test_rows_are_listed_in_creation_order(client: AsyncClient) -> None:
    first = await create(client)
    second = await create(client, countryToId=COUNTRY_BY)
    third = await create(client, countryToId=COUNTRY_BY)
    view = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    assert [item["id"] for item in view.json()["rows"]] == [first["id"], second["id"], third["id"]]


async def test_batch_cost_paste_is_one_atomic_undo(client: AsyncClient) -> None:
    first, second = await create(client), await create(client)
    params = {"session_id": "batch-test"}
    cells = [
        {"rowId": first["id"], "field": "freightRateRub", "value": 10},
        {"rowId": first["id"], "field": "pprRateRub", "value": 0},
        {"rowId": first["id"], "field": "deliveryRateRub", "value": 20},
        {"rowId": second["id"], "field": "freightRateUsd", "value": 2},
        {"rowId": first["id"], "field": "note", "value": "тест"},
    ]
    response = await client.patch(
        "/api/logistics/rates/batch",
        headers=ADMIN_HEADERS,
        params=params,
        json={"periodDate": PERIOD, "updates": cells},
    )
    assert response.status_code == 200, response.text
    undo = await client.post(
        "/api/logistics/rates/undo",
        headers=ADMIN_HEADERS,
        params=params,
        json={"section": "logisticsRates", "reportMonth": PERIOD},
    )
    assert undo.json()["applied"] is True, undo.text
    view = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    for row in view.json()["rows"]:
        assert row["freightRateRub"] is None
        assert row["freightRateUsd"] is None
        assert row["pprRateRub"] is None
        assert row["deliveryRateRub"] is None
        assert row["note"] is None
    redo = await client.post(
        "/api/logistics/rates/redo",
        headers=ADMIN_HEADERS,
        params=params,
        json={"section": "logisticsRates", "reportMonth": PERIOD},
    )
    assert redo.json()["applied"] is True, redo.text
    note = await client.patch(
        "/api/logistics/rates/batch",
        headers=ADMIN_HEADERS,
        params=params,
        json={"periodDate": PERIOD, "updates": [{"rowId": first["id"], "field": "note", "value": "новое"}]},
    )
    assert note.status_code == 200, note.text
    invalid = [
        {"rowId": second["id"], "field": "pprRateRub", "value": 3},
        {"rowId": first["id"], "field": "assetId", "value": ORG},
    ]
    rejected = await client.patch(
        "/api/logistics/rates/batch",
        headers=ADMIN_HEADERS,
        params=params,
        json={"periodDate": PERIOD, "updates": invalid},
    )
    assert rejected.status_code == 400
    view = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    assert next(row for row in view.json()["rows"] if row["id"] == second["id"])["pprRateRub"] is None


async def test_costs_lock_when_complete_and_undo_reopens_each_period(client: AsyncClient) -> None:
    row = await create(client)
    url = f"/api/logistics/rates/{row['id']}"
    params = {"session_id": "cost-session"}

    async def patch(field: str, value: object, period: str = PERIOD) -> Response:
        return await client.patch(
            url, headers=ADMIN_HEADERS, params=params, json={"periodDate": period, "field": field, "value": value}
        )

    assert (await patch("note", "черновик")).status_code == 200
    original = await patch("freightRateUsd", 1.23)
    assert original.status_code == 200
    original_rub = original.json()["freightRateRub"]
    assert (await patch("freightRateRub", round(original_rub + 0.01, 2))).status_code == 200
    undo_pair = await client.post(
        "/api/logistics/rates/undo",
        headers=ADMIN_HEADERS,
        params=params,
        json={"section": "logisticsRates", "reportMonth": PERIOD},
    )
    assert undo_pair.json()["applied"] is True, undo_pair.text
    restored = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    assert restored.json()["rows"][0]["freightRateRub"] == original_rub
    assert restored.json()["rows"][0]["freightRateUsd"] == 1.23
    assert (await patch("pprRateRub", 0)).status_code == 200
    completed = await patch("deliveryRateRub", 100)
    assert completed.status_code == 200, completed.text
    assert (await patch("freightRateRub", 200)).status_code == 400

    undo = await client.post(
        "/api/logistics/rates/undo",
        headers=ADMIN_HEADERS,
        params=params,
        json={"section": "logisticsRates", "reportMonth": PERIOD},
    )
    assert undo.json()["applied"] is True, undo.text
    view = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    assert view.json()["rows"][0]["deliveryRateRub"] is None
    redo = await client.post(
        "/api/logistics/rates/redo",
        headers=ADMIN_HEADERS,
        params=params,
        json={"section": "logisticsRates", "reportMonth": PERIOD},
    )
    assert redo.json()["applied"] is True, redo.text
    no_history = await client.post(
        "/api/logistics/rates/undo",
        headers=ADMIN_HEADERS,
        params={"session_id": "new-session"},
        json={"section": "logisticsRates", "reportMonth": PERIOD},
    )
    assert no_history.json()["applied"] is False
    assert (await patch("freightRateRub", 10)).status_code == 400
    undo_again = await client.post(
        "/api/logistics/rates/undo",
        headers=ADMIN_HEADERS,
        params=params,
        json={"section": "logisticsRates", "reportMonth": PERIOD},
    )
    assert undo_again.json()["applied"] is True
    assert (await patch("deliveryRateRub", 101)).status_code == 200
    assert (await patch("note", "закрыто")).status_code == 200

    # Existing route, new month: no costs yet, so the cost half is editable.
    newer = await patch("freightRateRub", 17, "2026-12-01")
    assert newer.status_code == 200, newer.text
    assert newer.json()["freightRateRub"] == 17
    assert newer.json()["pprRateRub"] is None


async def test_create_is_undoable_and_redoable(client: AsyncClient) -> None:
    row = await create(client)
    state = await client.get(
        "/api/logistics/rates/undo-state",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test", "period_date": PERIOD},
    )
    assert state.json()["canUndo"] is True
    undone = await client.post(
        "/api/logistics/rates/undo",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
        json={"section": "logisticsRates", "reportMonth": PERIOD},
    )
    assert undone.status_code == 200, undone.text
    assert undone.json()["applied"] is True
    view = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    assert all(item["id"] != row["id"] for item in view.json()["rows"])
    redone = await client.post(
        "/api/logistics/rates/redo",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
        json={"section": "logisticsRates", "reportMonth": PERIOD},
    )
    assert redone.status_code == 200, redone.text
    assert redone.json()["applied"] is True
    view = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    assert any(item["id"] == row["id"] for item in view.json()["rows"])


@pytest.mark.real_schema
async def test_two_first_cost_edits_share_one_route_cost(client, my_engine) -> None:
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from sqlmodel import col, select
    from sqlmodel.ext.asyncio.session import AsyncSession

    from src.auth.models import User
    from src.logistics.models import LogisticsDeliveryCost
    from src.logistics.rates import update_rate_cell

    route = await create(client)
    route_id = UUID(route["id"])
    session_factory = async_sessionmaker(my_engine, class_=AsyncSession, expire_on_commit=False)

    async def write(field: str, value: str) -> None:
        async with session_factory.begin() as session:
            editor = (await session.exec(select(User).where(User.email == "admin@example.ru"))).one()
            await update_rate_cell(
                session,
                route_id=route_id,
                field=field,
                value=value,
                period=date.fromisoformat(PERIOD),
                editor=editor,
            )

    await asyncio.gather(write("freightRateRub", "500"), write("pprRateRub", "200"))
    async with session_factory() as session:
        result = await session.exec(
            select(LogisticsDeliveryCost).where(col(LogisticsDeliveryCost.route_id) == route_id)
        )
        cost = result.one()
        assert (cost.freight_rate_rub, cost.ppr_rate_rub) == (500, 200)


async def test_rate_audit_uses_cost_or_empty_route_per_period(client: AsyncClient, db_session) -> None:
    row = await create(client)
    route_id = UUID(row["id"])
    await db_session.execute(
        text(
            "UPDATE l_delivery_routes SET created_at='2025-01-02T03:04:05Z', "
            "updated_at='2025-01-03T03:04:05Z', updater_user_id=NULL WHERE id=:route"
        ),
        {"route": route_id},
    )
    await db_session.execute(
        text(
            "INSERT INTO l_delivery_costs (id, route_id, period_date, created_at, updated_at, updater_user_id, note) "
            "VALUES (gen_random_uuid(), :route, '2026-11-01', '2026-11-02T03:04:05Z', "
            "'2026-11-03T03:04:05Z', (SELECT id FROM app_users WHERE email='admin@example.ru'), '   ')"
        ),
        {"route": route_id},
    )

    async def read(month: int) -> dict[str, Any]:
        response = await client.get(
            "/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": month, "year": 2026}
        )
        assert response.status_code == 200
        return next(item for item in response.json()["rows"] if item["id"] == str(route_id))

    empty = await read(11)
    assert empty["createdAt"].startswith("2025-01-02T03:04:05")
    assert empty["updatedAt"].startswith("2025-01-03T03:04:05")
    assert empty["updatedBy"] == ""
    await db_session.execute(
        text("UPDATE l_delivery_costs SET note='comment' WHERE route_id=:route"),
        {"route": route_id},
    )
    note_only = await read(11)
    assert note_only["createdAt"].startswith("2026-11-02T03:04:05")
    assert note_only["updatedBy"] == "Admin User"
    await db_session.execute(
        text("UPDATE l_delivery_costs SET note=NULL, freight_rate_rub=1 WHERE route_id=:route"),
        {"route": route_id},
    )
    filled = await read(11)
    assert filled["createdAt"].startswith("2026-11-02T03:04:05")
    assert filled["updatedAt"].startswith("2026-11-03T03:04:05")
    assert filled["updatedBy"] == "Admin User"
    carried = await read(12)
    assert (carried["createdAt"], carried["updatedAt"], carried["updatedBy"]) == (
        empty["createdAt"],
        empty["updatedAt"],
        empty["updatedBy"],
    )


async def test_delivery_tables_supply_timestamps_on_raw_insert(db_session) -> None:
    route_id, created, updated = (
        await db_session.exec(
            text(
                "INSERT INTO l_delivery_routes "
                " (id, period_date, org_id, transport_type_id, loading_tons, price_kind) "
                "VALUES (gen_random_uuid(), DATE '2026-11-01', :org, :transport, 10, 'INDICATIVE') "
                "RETURNING id, created_at, updated_at"
            ),
            params={
                "org": UUID(ORG),
                "transport": UUID(TRANSPORT_AUTO),
            },
        )
    ).one()
    assert created is not None
    assert updated == created
    cost_timestamps = (
        await db_session.exec(
            text(
                "INSERT INTO l_delivery_costs (id, route_id, period_date) "
                "VALUES (gen_random_uuid(), :route, DATE '2026-11-01') RETURNING created_at, updated_at"
            ),
            params={"route": route_id},
        )
    ).one()
    assert tuple(cost_timestamps) == (created, updated)


async def test_deviations_compare_previous_period(client: AsyncClient, db_session) -> None:
    row = await create(client, freightRateRub=200)
    await db_session.execute(
        text(
            "INSERT INTO l_delivery_costs "
            "(id, route_id, period_date, freight_rate_rub, freight_rate_usd) "
            "VALUES (gen_random_uuid(), :route, '2026-12-01', 250, 3)"
        ),
        {"route": UUID(row["id"])},
    )
    result = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 12, "year": 2026})
    current = next(item for item in result.json()["rows"] if item["id"] == row["id"])
    assert current["prevNetRateRub"] == 200
    assert current["deviationRub"] == 50
    assert current["deviationPercent"] == 25


async def test_immutable_rate_with_initial_cost_can_be_deleted_and_restored(client: AsyncClient, monkeypatch) -> None:
    from src.logistics import router

    original = router.publish_rows_changed
    published_periods = set()

    async def record(store, **kwargs: Any) -> None:  # noqa: ANN401 — forward the publisher's arguments
        published_periods.add(kwargs["report_month"])
        await original(store, **kwargs)

    monkeypatch.setattr(router, "publish_rows_changed", record)

    row = await create(client, freightRateUsd=2.0, note="Initial")
    assert row["freightRateRub"] == 167.8
    later = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 12, "year": 2026})
    assert later.json()["rows"][0]["freightRateRub"] is None
    published_periods.clear()
    deleted = await client.delete(
        f"/api/logistics/rates/{row['id']}", headers=ADMIN_HEADERS, params={"session_id": "rates-test"}
    )
    assert deleted.status_code == 204
    assert {PERIOD, "2026-12-01"} <= published_periods
    undo = await client.post(
        "/api/logistics/rates/undo",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
        json={"reportMonth": PERIOD},
    )
    assert undo.status_code == 200, undo.text
    assert undo.json()["applied"], undo.text
    restored = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    assert restored.json()["rows"][0]["freightRateRub"] == 167.8
