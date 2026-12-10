"""Tests for the «Логистика» dictionaries read from the external `dict` schema."""

# ruff: noqa: S608 — every interpolated identifier is a generated test schema.

from datetime import UTC, datetime
from uuid import uuid4

from conftest import signed_identity_headers
from httpx2 import AsyncClient
from sqlalchemy import text
from sqlmodel import col, select

from src.auth.models import Project
from src.logistics.constants import (
    FALLBACK_ORG_PREFIXES,
    FALLBACK_TRANSPORT_TYPES,
    LOGISTICS_PROJECT_KEY,
)
from src.logistics.models import LogisticsPriceKind

ADMIN_HEADERS = signed_identity_headers(email="admin@example.ru", name="Admin User")
VIEWER_HEADERS = signed_identity_headers(email="viewer@example.ru", name="Viewer User")

# One instant, used as the `deleted_at` of every archived fixture row.
ARCHIVED_AT = datetime(2026, 1, 1, tzinfo=UTC)

DICTIONARY_PATHS = (
    "/api/logistics/dictionaries/countries",
    "/api/logistics/dictionaries/regions",
    "/api/logistics/dictionaries/routepoints",
    "/api/logistics/dictionaries/transport-types",
    "/api/logistics/dictionaries/orgs",
    "/api/logistics/dictionaries/product-groups",
    "/api/logistics/users",
)


def _use_absent_schema(monkeypatch) -> str:
    """Point the reader at a throwaway schema that certainly does not exist.

    The real `dict` schema may exist on a developer's database (and must never
    be created or dropped by the tests), so every test works in its own
    `rc_test_dict_*` schema. DDL is transactional here: the outer test
    transaction rolls it back on teardown.
    """
    schema = f"rc_test_dict_{uuid4().hex[:10]}"
    monkeypatch.setattr("src.logistics.dictionaries.LOGISTICS_SOURCE_SCHEMA", schema)
    return schema


async def _create_schema(session, schema: str) -> None:
    await session.execute(text(f'CREATE SCHEMA "{schema}"'))


# ─── Access ────────────────────────────────────────────────────────────────


async def test_dictionaries_require_the_project_admin(client: AsyncClient) -> None:
    for path in DICTIONARY_PATHS:
        response = await client.get(path, headers=VIEWER_HEADERS)
        assert response.status_code == 403, path
        assert "Логистика" in response.json()["detail"]


async def test_the_logistics_project_and_price_kind_enum_exist(db_session) -> None:
    project = (await db_session.exec(select(Project).where(col(Project.key) == LOGISTICS_PROJECT_KEY))).one()
    assert project.name == "Логистика"
    labels = (
        await db_session.execute(
            text(
                "SELECT e.enumlabel FROM pg_enum e "
                "JOIN pg_type t ON t.oid = e.enumtypid "
                "JOIN pg_namespace n ON n.oid = t.typnamespace "
                "WHERE n.nspname = current_schema() AND t.typname = 'logistics_price_kind' "
                "ORDER BY e.enumsortorder"
            )
        )
    ).all()
    assert [row.enumlabel for row in labels] == ["INDICATIVE", "PRICE"]
    assert [kind.value for kind in LogisticsPriceKind] == ["INDICATIVE", "PRICE"]
    retired = await db_session.execute(text("SELECT to_regclass('l_hazard_classes') IS NULL"))
    assert retired.scalar_one() is True


async def test_product_groups_carry_the_hazard_and_tariff_flags(client: AsyncClient) -> None:
    response = await client.get("/api/logistics/dictionaries/product-groups", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "external"
    by_code = {row["code"]: row for row in body["rows"]}
    assert by_code["001"]["name"] == "Аммиак"
    assert by_code["001"]["isHazardous"] is False
    assert by_code["001"]["tariffNomenclature"] == "2111"
    assert by_code["003"]["isHazardous"] is True
    assert by_code["003"]["tariffNomenclature"] == "2113"
    assert "004" not in by_code  # soft-deleted


# ─── Fallback values (the external table is absent) ────────────────────────


async def test_countries_fall_back_to_the_demo_list(client: AsyncClient, monkeypatch) -> None:
    _use_absent_schema(monkeypatch)
    response = await client.get("/api/logistics/dictionaries/countries", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "fallback"
    assert [(row["shortname"], row["market"]) for row in body["rows"]] == [
        ("Россия", "РФ"),
        ("Беларусь", "БЗ"),
        ("Казахстан", "БЗ"),
        ("Германия", "ДЗ"),
    ]
    russia = body["rows"][0]
    assert (russia["fullname"], russia["alpha2"], russia["alpha3"]) == (
        "Российская Федерация",
        "RU",
        "RUS",
    )
    assert (russia["sng"], russia["ts"], russia["brics"], russia["eu"]) == (
        False,
        False,
        True,
        False,
    )
    assert all(row["id"].startswith("fallback-country:") for row in body["rows"])


async def test_transport_falls_back_to_the_demo_matrix(client: AsyncClient, monkeypatch) -> None:
    _use_absent_schema(monkeypatch)
    response = await client.get("/api/logistics/dictionaries/transport-types", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "fallback"
    assert [(row["transportType"], row["vehicleType"]) for row in body["rows"]] == [
        (transport, vehicle) for transport, vehicles in FALLBACK_TRANSPORT_TYPES for vehicle in vehicles
    ]


async def test_orgs_fall_back_to_the_demo_list(client: AsyncClient, monkeypatch) -> None:
    _use_absent_schema(monkeypatch)
    response = await client.get("/api/logistics/dictionaries/orgs", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "fallback"
    assert [row["prefixRu"] for row in body["rows"]] == list(FALLBACK_ORG_PREFIXES)


# ─── External rows ─────────────────────────────────────────────────────────


async def test_countries_read_shortnames_and_market(client: AsyncClient, db_session, monkeypatch) -> None:
    schema = _use_absent_schema(monkeypatch)
    await _create_schema(db_session, schema)
    await db_session.execute(
        text(
            f'CREATE TABLE "{schema}".countries '
            "(id uuid PRIMARY KEY, shortname text NOT NULL, fullname text NULL, "
            "alpha2 text NULL, alpha3 text NULL, sng boolean NULL, ts boolean NULL, "
            "brics boolean NULL, eu boolean NULL, deleted_at timestamptz NULL)"
        )
    )
    rows = [
        (uuid4(), "Россия", "Российская Федерация", "RU", "RUS", False, False, True, False, None),
        (uuid4(), "Казахстан", "Казахстан", "KZ", "KAZ", True, False, False, False, None),
        (uuid4(), "Беларусь", "Беларусь", "BY", "BLR", False, True, False, False, None),
        (uuid4(), "Германия", "Германия", "DE", "DEU", False, False, False, True, None),
        (uuid4(), "Архив", "Архив", "RU", "RUS", False, False, False, False, ARCHIVED_AT),
    ]
    for row_id, shortname, fullname, alpha2, alpha3, ts, sng, brics, eu, deleted_at in rows:
        await db_session.execute(
            text(
                f'INSERT INTO "{schema}".countries '
                "(id, shortname, fullname, alpha2, alpha3, ts, sng, brics, eu, deleted_at) "
                "VALUES (:id, :shortname, :fullname, :alpha2, :alpha3, :ts, :sng, :brics, :eu, :deleted_at)"
            ).bindparams(
                id=row_id,
                shortname=shortname,
                fullname=fullname,
                alpha2=alpha2,
                alpha3=alpha3,
                ts=ts,
                sng=sng,
                brics=brics,
                eu=eu,
                deleted_at=deleted_at,
            ),
        )
    response = await client.get("/api/logistics/dictionaries/countries", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "external"
    assert [(row["shortname"], row["market"]) for row in body["rows"]] == [
        ("Россия", "РФ"),
        ("Беларусь", "БЗ"),
        ("Казахстан", "БЗ"),
        ("Германия", "ДЗ"),
    ]
    russia, germany = body["rows"][0], body["rows"][3]
    assert (russia["fullname"], russia["alpha2"], russia["alpha3"]) == (
        "Российская Федерация",
        "RU",
        "RUS",
    )
    assert (russia["sng"], russia["ts"], russia["brics"], russia["eu"]) == (
        False,
        False,
        True,
        False,
    )
    assert (germany["sng"], germany["ts"], germany["brics"], germany["eu"]) == (
        False,
        False,
        False,
        True,
    )


async def test_nullable_group_flags_do_not_break_the_dictionaries(client: AsyncClient, db_session, monkeypatch) -> None:
    """The corporate columns are nullable; every reader must normalize NULL."""
    schema = _use_absent_schema(monkeypatch)
    monkeypatch.setattr("src.mappings.dictionaries.MAPPINGS_SOURCE_SCHEMA", schema)
    await _create_schema(db_session, schema)
    await db_session.execute(
        text(
            f'CREATE TABLE "{schema}".product_groups '
            "(id uuid PRIMARY KEY, code text NOT NULL, name text NOT NULL, "
            "is_hazardous boolean NULL, tariff_nomenclature char(6) NULL, parent_id uuid NULL, "
            "created_at timestamptz NULL, updated_at timestamptz NULL, deleted_at timestamptz NULL)"
        )
    )
    await db_session.execute(
        text(
            f'INSERT INTO "{schema}".product_groups (id, code, name, is_hazardous, tariff_nomenclature) '
            "VALUES ('00000000-0000-0000-0000-000000000501', '001', 'Аммиак', NULL, NULL)"
        )
    )
    for path in (
        "/api/logistics/dictionaries/product-groups",
        "/api/logistics/dictionaries/nomenclature",
        "/api/mappings/dictionaries/product-groups",
        "/api/mappings/dictionaries/nomenclature",
    ):
        response = await client.get(path, headers=ADMIN_HEADERS)
        assert response.status_code == 200, (path, response.text)
        rows = response.json()["rows"]
        group = next(row for row in rows if row.get("code") == "001" and row.get("name") == "Аммиак")
        # The flat group options feed the rates reference, where an unset flag
        # means «не опасный»; the nomenclature TREE keeps NULL so its boolean
        # cell is empty instead of showing an unchecked checkbox.
        assert group["isHazardous"] is (None if path.endswith("/nomenclature") else False)
        assert group["tariffNomenclature"] == ""


async def test_logistics_nomenclature_matches_mappings(client: AsyncClient) -> None:
    """The new tab reads the same corporate dict tree as «Мэппинги»."""
    response = await client.get("/api/logistics/dictionaries/nomenclature", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body.keys() >= {"source", "rows"}
    assert all({"id", "itemType", "code", "name", "parentId", "childCount"} <= row.keys() for row in body["rows"])
    # Direct children only: the nested group counts, its product does not.
    assert {row["name"]: row["childCount"] for row in body["rows"]} == {
        "Аммиак": 3,
        "Аммиак, т": 0,
        "Аммиак, шт": 0,
        "Карбамид": 1,
        "Карбамид, т": 0,
        "Сода кальцинированная": 1,
        "Сода кальцинированная, т": 0,
    }
    soda = next(row for row in body["rows"] if row["name"] == "Сода кальцинированная")
    assert (soda["itemType"], soda["isHazardous"], soda["tariffNomenclature"]) == ("Группа", True, "2113")
    # «Опасный» belongs to the group and is projected onto its products;
    # «ЕТСНГ» stays group-only, so every product carries an empty string.
    ammonia = next(row for row in body["rows"] if row["name"] == "Аммиак, т")
    soda_product = next(row for row in body["rows"] if row["name"] == "Сода кальцинированная, т")
    assert (ammonia["isHazardous"], ammonia["tariffNomenclature"]) == (False, "")
    assert (soda_product["isHazardous"], soda_product["tariffNomenclature"]) == (True, "")


async def test_regions_are_grouped_by_district_and_hide_deleted_subjects(client: AsyncClient) -> None:
    response = await client.get("/api/logistics/dictionaries/regions", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "external"
    assert [(row["code"], row["districtShortname"]) for row in body["rows"]] == [
        ("012", "ПФО"),
        ("001", "ЦФО"),
        ("002", "ЦФО"),
    ]
    moscow = next(row for row in body["rows"] if row["code"] == "001")
    assert moscow["districtFullname"] == "Центральный федеральный округ"
    assert (moscow["shortname"], moscow["fullname"]) == ("Москва", "г. Москва")


async def test_routepoints_resolve_reference_labels(client: AsyncClient) -> None:
    response = await client.get("/api/logistics/dictionaries/routepoints", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "external"
    by_name = {row["name"]: row for row in body["rows"]}
    assert set(by_name) == {"Москва, станция", "Санкт-Петербург, порт", "Минск, терминал"}
    moscow = by_name["Москва, станция"]
    assert (moscow["code"], moscow["routepointTypeName"]) == ("770000", "Станция")
    assert moscow["countryName"] == "Россия"
    assert "transportTypeName" not in moscow
    assert moscow["regionName"] == "Москва"
    assert moscow["station"] == "Москва-Пассажирская"
    minsk = by_name["Минск, терминал"]
    assert minsk["code"] == ""
    assert (minsk["street"], minsk["building"]) == ("Ленина", "1")


async def test_routepoints_without_street_and_building(client: AsyncClient, db_session, monkeypatch) -> None:
    schema = _use_absent_schema(monkeypatch)
    await _create_schema(db_session, schema)
    await db_session.execute(
        text(
            f'CREATE TABLE "{schema}".routepoints (id uuid PRIMARY KEY, name text NOT NULL, code text, '
            "routepoint_type_id uuid, country_id uuid, region_id uuid, city text, city_district text, "
            "settlement text, station text, port text, address text, deleted_at timestamptz)"
        )
    )
    await db_session.execute(
        text(f"INSERT INTO \"{schema}\".routepoints (id, name) VALUES ('00000000-0000-0000-0000-000000000001', 'Test')")
    )
    response = await client.get("/api/logistics/dictionaries/routepoints", headers=ADMIN_HEADERS)
    assert response.status_code == 200, response.text
    assert response.json()["rows"][0]["street"] == ""
    assert response.json()["rows"][0]["building"] == ""


async def test_an_empty_external_table_is_not_replaced_by_the_fallback(
    client: AsyncClient, db_session, monkeypatch
) -> None:
    schema = _use_absent_schema(monkeypatch)
    await _create_schema(db_session, schema)
    await db_session.execute(
        text(
            f'CREATE TABLE "{schema}".countries '
            "(id uuid PRIMARY KEY, shortname text NOT NULL, fullname text NULL, "
            "alpha2 text NULL, alpha3 text NULL, sng boolean NULL, ts boolean NULL, "
            "brics boolean NULL, eu boolean NULL, deleted_at timestamptz NULL)"
        )
    )
    response = await client.get("/api/logistics/dictionaries/countries", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    assert response.json() == {"source": "external", "rows": []}


async def test_transport_types_are_grouped_and_sorted(client: AsyncClient, db_session, monkeypatch) -> None:
    schema = _use_absent_schema(monkeypatch)
    await _create_schema(db_session, schema)
    await db_session.execute(
        text(
            f'CREATE TABLE "{schema}".transport_types '
            "(id uuid PRIMARY KEY, code text NOT NULL, shortname text NOT NULL, "
            "fullname text NOT NULL, deleted_at timestamptz NULL)"
        )
    )
    await db_session.execute(
        text(
            f'CREATE TABLE "{schema}".vehicle_types '
            "(id uuid PRIMARY KEY, name text NOT NULL, deleted_at timestamptz NULL)"
        )
    )
    await db_session.execute(
        text(
            f'CREATE TABLE "{schema}".transport_types_vehicle_types '
            "(id uuid PRIMARY KEY, transport_type_id uuid NOT NULL, "
            "vehicle_type_id uuid NOT NULL, deleted_at timestamptz NULL)"
        )
    )
    road, auto, sea, air, archived = uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
    for transport_id, shortname, deleted_at in (
        (road, "Железнодорожный", None),
        (auto, "Автомобильный", None),
        (sea, "Морской", None),
        (air, "Воздушный", None),
        (archived, "Архивный", ARCHIVED_AT),
    ):
        await db_session.execute(
            text(
                f'INSERT INTO "{schema}".transport_types '
                "(id, code, shortname, fullname, deleted_at) "
                "VALUES (:id, :code, :shortname, :fullname, :deleted_at)"
            ).bindparams(
                id=transport_id,
                code=shortname,
                shortname=shortname,
                fullname=f"{shortname} транспорт",
                deleted_at=deleted_at,
            )
        )
    tank, gondola, tent, deleted_vehicle = uuid4(), uuid4(), uuid4(), uuid4()
    duplicate_gondola = uuid4()
    for vehicle_id, name, deleted_at in (
        (tank, "Цистерна", None),
        (gondola, "Полувагон", None),
        (tent, "Тент", None),
        (deleted_vehicle, "Удалённый", ARCHIVED_AT),
        # The corporate schema is read-only and may carry the same label twice.
        (duplicate_gondola, "Полувагон", None),
    ):
        await db_session.execute(
            text(
                f'INSERT INTO "{schema}".vehicle_types (id, name, deleted_at) VALUES (:id, :name, :deleted_at)'
            ).bindparams(id=vehicle_id, name=name, deleted_at=deleted_at)
        )
    for transport_id, vehicle_id, deleted_at in (
        (road, tank, None),
        (road, gondola, None),
        (auto, tent, None),
        # Repeated active pairs and duplicate vehicle labels must not duplicate
        # the rendered rows (the corporate mapping table has no UNIQUE key).
        (road, tank, None),
        (road, duplicate_gondola, None),
        # A deleted mapping and a mapping to a deleted vehicle are ignored.
        (auto, gondola, ARCHIVED_AT),
        (auto, deleted_vehicle, None),
        (archived, tent, None),
        # The same vehicle card is valid for two transport types. The rendered
        # row ids must still be unique or «visible rows» export is refused.
        (sea, tent, None),
    ):
        await db_session.execute(
            text(
                f'INSERT INTO "{schema}".transport_types_vehicle_types '
                "(id, transport_type_id, vehicle_type_id, deleted_at) "
                "VALUES (:id, :transport_id, :vehicle_id, :deleted_at)"
            ).bindparams(
                id=uuid4(),
                transport_id=transport_id,
                vehicle_id=vehicle_id,
                deleted_at=deleted_at,
            )
        )
    response = await client.get("/api/logistics/dictionaries/transport-types", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "external"
    assert [(row["transportType"], row["vehicleType"]) for row in body["rows"]] == [
        ("Автомобильный", "Тент"),
        # A type with no mappings keeps one row with an empty vehicle cell.
        ("Воздушный", ""),
        ("Железнодорожный", "Полувагон"),
        ("Железнодорожный", "Цистерна"),
        ("Морской", "Тент"),
    ]
    # Consecutive rows of one type share the id the grid merges on.
    assert body["rows"][2]["transportTypeId"] == body["rows"][3]["transportTypeId"]
    assert body["rows"][0]["transportTypeId"] != body["rows"][2]["transportTypeId"]
    # «Тент» belongs to both a road and a sea type: id from the vehicle alone
    # would repeat and the export would reject the row list as duplicated.
    ids = [row["id"] for row in body["rows"]]
    assert len(set(ids)) == len(ids)
    exported = await client.post(
        "/api/logistics/export",
        headers=ADMIN_HEADERS,
        json={
            "section": "logisticsTransportTypes",
            "columns": [{"key": "transportType", "headerPath": ["Тип транспорта"], "width": 20}],
            "rowIds": ids,
            "fileName": "transport-types.xlsx",
        },
    )
    assert exported.status_code == 200, exported.text


async def test_orgs_read_all_prefixes(client: AsyncClient, db_session, monkeypatch) -> None:
    schema = _use_absent_schema(monkeypatch)
    await _create_schema(db_session, schema)
    await db_session.execute(
        text(
            f'CREATE TABLE "{schema}".orgs (id uuid PRIMARY KEY, branch text NULL, '
            "shortname text NULL, fullname text NULL, inn text NULL, prefix_ru text NOT NULL, "
            "prefix_en text NULL, entry_date date NULL, exit_date date NULL, "
            "created_at timestamptz NULL, updated_at timestamptz NULL, "
            "deleted_at timestamptz NULL)"
        )
    )
    for org_id, prefix, deleted_at in (
        (uuid4(), "Сода", None),
        (uuid4(), "БСК", None),
        (uuid4(), "Архив", ARCHIVED_AT),
    ):
        await db_session.execute(
            text(
                f'INSERT INTO "{schema}".orgs (id, prefix_ru, prefix_en, shortname, fullname, deleted_at) '
                "VALUES (:id, :prefix, :prefix, :prefix, :prefix, :deleted_at)"
            ).bindparams(id=org_id, prefix=prefix, deleted_at=deleted_at)
        )
    response = await client.get("/api/logistics/dictionaries/orgs", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "external"
    assert [row["prefixRu"] for row in body["rows"]] == ["БСК", "Сода"]
    # The dictionary now carries the full organization card, not just a prefix.
    assert "fullname" in body["rows"][0]
    assert "inn" in body["rows"][0]
    assert "createdAt" in body["rows"][0]
