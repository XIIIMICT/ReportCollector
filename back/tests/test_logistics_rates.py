"""The «Ставки» main table: validation, computed columns and undo."""

from typing import Any

from conftest import signed_identity_headers
from httpx2 import AsyncClient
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
        "countryFromId": COUNTRY_RU,
        "countryToId": COUNTRY_DE,
        "transportTypeId": TRANSPORT_AUTO,
        "vehicleTypeId": VEHICLE_TENT,
        "loadingTons": 10.5,
        "priceKind": "INDICATIVE",
    }
    values.update({key: value for key, value in overrides.items() if key in ROUTE_KEYS})
    return values


async def patch_cell(
    client: AsyncClient,
    row_id: object,
    field: str,
    value: object,
    period: str = PERIOD,
) -> dict[str, Any]:
    response = await client.patch(
        f"/api/logistics/rates/{row_id}",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
        json={"periodDate": period, "field": field, "value": value},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def create(client: AsyncClient, **overrides: object) -> dict[str, Any]:
    """Create the route, then fill any cost fields through the period PATCH."""
    response = await client.post(
        "/api/logistics/rates",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
        json=payload(**overrides),
    )
    assert response.status_code == 201, response.text
    row_id = str(response.json()["id"])
    period = str(overrides.get("periodDate", PERIOD))
    for field, value in overrides.items():
        if field in ROUTE_KEYS or field == "netRateRub" or value is None:
            continue
        await patch_cell(client, row_id, field, value, period)
    view = await client.get(
        "/api/logistics/rates",
        headers=ADMIN_HEADERS,
        params={"month": int(period[5:7]), "year": int(period[:4])},
    )
    return next(item for item in view.json()["rows"] if item["id"] == row_id)


async def test_rates_are_admin_only(client: AsyncClient) -> None:
    response = await client.get("/api/logistics/rates", headers=VIEWER_HEADERS, params={"month": 11, "year": 2026})
    assert response.status_code == 403


async def test_create_reads_computed_columns(client: AsyncClient) -> None:
    row = await create(client, freightRateRub=100.0, pprRateRub=200.0, deliveryRateRub=300.0)
    assert row["assetName"] == "БСК"
    assert row["countryFromName"] == "Россия"
    assert row["transportTypeName"] == "Автомобильный"
    assert row["vehicleTypeName"] == "Тент"
    assert row["direction"] == "ДЗ"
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
    patched = await client.patch(
        f"/api/logistics/rates/{row['id']}",
        headers=ADMIN_HEADERS,
        json={"field": "destinationPointId", "value": ROUTEPOINT_A},
    )
    assert patched.status_code == 400
    assert "недоступно" in patched.json()["detail"]

    archived = await client.post(
        "/api/logistics/rates",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
        json=payload(originPointId=ROUTEPOINT_ARCHIVED),
    )
    assert archived.status_code == 400
    assert "помечено на удаление" in archived.json()["detail"]


async def test_periods_come_only_from_months_with_a_usd_rate(client: AsyncClient) -> None:
    response = await client.get("/api/logistics/rates/periods", headers=ADMIN_HEADERS)
    assert response.status_code == 200, response.text
    periods = response.json()
    assert {"year": 2026, "month": 11} in periods
    assert periods == sorted(periods, key=lambda item: (item["year"], item["month"]), reverse=True)
    # The source spans 2025-01…2027-12; a month outside it cannot be selected.
    unavailable = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 1, "year": 2029})
    assert unavailable.status_code == 400
    assert "недоступен" in unavailable.json()["detail"]


async def test_net_rate_is_derived_from_the_three_rub_rates(client: AsyncClient) -> None:
    # The net is never typed: the server sums the three cost cells.
    row = await create(client, freightRateRub=100.0, pprRateRub=200.0, deliveryRateRub=300.0)
    assert row["netRateRub"] == 600.0
    patched = await client.patch(
        f"/api/logistics/rates/{row['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
        json={"field": "freightRateRub", "value": 150.0},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["netRateRub"] == 650.0
    assert patched.json()["netRateUsd"] == 7.75
    # The calculated cell is not editable.
    refused = await client.patch(
        f"/api/logistics/rates/{row['id']}",
        headers=ADMIN_HEADERS,
        json={"field": "netRateRub", "value": 1.0},
    )
    assert refused.status_code == 400


async def test_editing_usd_recomputes_and_stores_rub(client: AsyncClient) -> None:
    row = await create(client)
    patched = await client.patch(
        f"/api/logistics/rates/{row['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
        json={"field": "freightRateUsd", "value": 2.0},
    )
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["freightRateUsd"] == 2.0
    # 2 * 83.90 = 167.80; the front-end never sent this value.
    assert body["freightRateRub"] == 167.8
    # The other two cost cells are still empty for this route: only the typed
    # freight rate contributes to the net.
    assert body["netRateRub"] == 167.8
    assert body["netRateUsd"] == 2.0
    stored = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    assert stored.json()["rows"][0]["freightRateRub"] == 167.8


async def test_editing_rub_recomputes_and_stores_usd(client: AsyncClient) -> None:
    row = await create(client)
    patched = await client.patch(
        f"/api/logistics/rates/{row['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
        json={"field": "pprRateRub", "value": 83.9},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["pprRateUsd"] == 1.0


async def test_undo_restores_both_currencies_after_a_usd_edit(client: AsyncClient) -> None:
    row = await create(client, freightRateRub=167.8)
    patch_response = await client.patch(
        f"/api/logistics/rates/{row['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
        json={"field": "freightRateUsd", "value": 1.0},
    )
    assert patch_response.status_code == 200
    assert patch_response.json()["freightRateRub"] == 83.9
    undone = await client.post(
        "/api/logistics/rates/undo",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
        json={"section": "logisticsRates", "reportMonth": PERIOD},
    )
    assert undone.status_code == 200, undone.text
    rows = (await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})).json()[
        "rows"
    ]
    assert rows[0]["freightRateRub"] == 167.8
    assert rows[0]["freightRateUsd"] == 2.0


async def test_deviations_compare_the_previous_month(client: AsyncClient) -> None:
    # ONE global route, with a cost row in each period it was filled in. The
    # November view compares that route's November cost with its October cost.
    route = await create(client, periodDate="2026-10-01", freightRateRub=100.0)
    assert route["deviationRub"] is None  # September has no cost for it
    assert route["prevNetRateRub"] is None

    await patch_cell(client, route["id"], "freightRateRub", 150.0, "2026-11-01")
    view = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    row = next(item for item in view.json()["rows"] if item["id"] == route["id"])
    # November's net (150) minus October's net (100).
    assert row["prevNetRateRub"] == 100.0
    assert row["prevNetRateUsd"] == 1.19
    assert row["deviationRub"] == 50.0
    net_usd = row["netRateUsd"]
    prev_usd = row["prevNetRateUsd"]
    assert isinstance(net_usd, (int, float))
    assert isinstance(prev_usd, (int, float))
    assert row["deviationUsd"] == round(net_usd - prev_usd, 2)
    # «%» is temporarily the same rub difference (no division yet).
    assert row["deviationPercent"] == row["deviationRub"]

    # A route created in November has no October cost to compare against.
    other = await create(client)
    assert other["deviationRub"] is None

    # A PATCH response carries the deviation too (the single-row read).
    patched = await patch_cell(client, route["id"], "pprRateRub", 250.0, "2026-11-01")
    assert patched["deviationRub"] == 300.0


async def test_direction_uses_the_destination_market_for_russian_departures(client: AsyncClient) -> None:
    # From Russia the direction is the DESTINATION market: РФ/БЗ/ДЗ.
    home = await create(client, countryFromId=COUNTRY_RU, countryToId=COUNTRY_RU)
    assert home["direction"] == "РФ"
    near_abroad = await create(client, countryFromId=COUNTRY_RU, countryToId=COUNTRY_BY)
    assert near_abroad["direction"] == "БЗ"
    far_abroad = await create(client, countryFromId=COUNTRY_RU, countryToId=COUNTRY_DE)
    assert far_abroad["direction"] == "ДЗ"
    # Any other departure is an import when it arrives in Russia, else an export.
    imported = await create(client, countryFromId=COUNTRY_DE, countryToId=COUNTRY_RU)
    assert imported["direction"] == "Импорт"
    exported = await create(client, countryFromId=COUNTRY_DE, countryToId=COUNTRY_BY)
    assert exported["direction"] == "Экспорт"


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
        json={"field": "productGroupId", "value": GROUP_AMMIAK},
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
        json={"field": "transportTypeId", "value": TRANSPORT_AUTO},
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
    # Cost cells are validated when they are first filled, per period.
    row = await create(client)
    for field, value in (("freightRateRub", -0.01), ("pprRateRub", 1.234)):
        response = await client.patch(
            f"/api/logistics/rates/{row['id']}",
            headers=ADMIN_HEADERS,
            json={"periodDate": PERIOD, "field": field, "value": value},
        )
        assert response.status_code == 400, (field, value, response.text)


async def test_archived_references_are_rejected_and_shown_deleted(client: AsyncClient, db_session) -> None:
    rejected = await client.post(
        "/api/logistics/rates",
        headers=ADMIN_HEADERS,
        json=payload(countryFromId=COUNTRY_ARCHIVED),
    )
    assert rejected.status_code == 400
    group_rejected = await client.post(
        "/api/logistics/rates",
        headers=ADMIN_HEADERS,
        json=payload(productGroupId=GROUP_ARCHIVED),
    )
    assert group_rejected.status_code == 400

    row = await create(client)
    await db_session.execute(
        text("UPDATE countries SET deleted_at = now() WHERE id = :id"),
        {"id": COUNTRY_DE},
    )
    view = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    assert view.status_code == 200
    shown = next(item for item in view.json()["rows"] if item["id"] == row["id"])
    assert shown["countryToName"] == "УДАЛЕНО: Германия"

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


async def test_route_is_global_and_cost_is_period_scoped(client: AsyncClient) -> None:
    """A route added in October is shown in November with empty cost cells."""
    route = await create(client, periodDate="2026-10-01", freightRateRub=100.0)
    november = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    shown = next(item for item in november.json()["rows"] if item["id"] == route["id"])
    assert shown["loadingTons"] == 10.5
    assert shown["freightRateRub"] is None
    assert shown["netRateRub"] is None

    # Filling the SAME route in November creates a second, independent cost row.
    await patch_cell(client, route["id"], "freightRateRub", 200.0, "2026-11-01")
    november = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    shown = next(item for item in november.json()["rows"] if item["id"] == route["id"])
    assert shown["freightRateRub"] == 200.0
    october = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 10, "year": 2026})
    earlier = next(item for item in october.json()["rows"] if item["id"] == route["id"])
    assert earlier["freightRateRub"] == 100.0


async def test_clearing_all_cost_cells_removes_the_cost_row(client: AsyncClient) -> None:
    row = await create(client, freightRateRub=100.0, note="Временная запись")
    assert row["freightRateRub"] == 100.0
    await patch_cell(client, row["id"], "freightRateRub", None, PERIOD)
    await patch_cell(client, row["id"], "note", None, PERIOD)
    view = await client.get("/api/logistics/rates", headers=ADMIN_HEADERS, params={"month": 11, "year": 2026})
    shown = next(item for item in view.json()["rows"] if item["id"] == row["id"])
    assert shown["freightRateRub"] is None
    assert shown["note"] is None
    # The route itself survives: only its cost row was removed.
    assert shown["loadingTons"] == 10.5


async def test_route_deletion_is_refused_while_any_cost_row_exists(client: AsyncClient) -> None:
    empty = await create(client)
    deleted = await client.delete(
        f"/api/logistics/rates/{empty['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
    )
    assert deleted.status_code == 204

    filled = await create(client, freightRateRub=100.0)
    refused = await client.delete(
        f"/api/logistics/rates/{filled['id']}",
        headers=ADMIN_HEADERS,
        params={"session_id": "rates-test"},
    )
    assert refused.status_code == 400
    assert "стоимости" in refused.json()["detail"]


async def test_cost_cannot_be_entered_before_the_route_period(client: AsyncClient) -> None:
    row = await create(client, periodDate="2026-11-01")
    refused = await client.patch(
        f"/api/logistics/rates/{row['id']}",
        headers=ADMIN_HEADERS,
        json={"periodDate": "2026-10-01", "field": "freightRateRub", "value": 100.0},
    )
    assert refused.status_code == 400
    assert "раньше" in refused.json()["detail"]
