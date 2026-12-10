"""Create corporate dictionary fixtures on a development database."""

# ruff: noqa: S608 — every interpolated identifier is a validated schema name.

import argparse
import asyncio
from datetime import date
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncConnection

from src.config import get_settings
from src.database import async_engine
from src.external_dict import create_external_dict, quote_schema

# The fixture's identifiers are fixed, so a re-run is a no-op and a demo row a
# developer referenced from a rate stays valid.
_COUNTRY_IDS = {
    "ru": "00000000-0000-0000-0000-000000000201",
    "by": "00000000-0000-0000-0000-000000000202",
    "kz": "00000000-0000-0000-0000-000000000205",
    "de": "00000000-0000-0000-0000-000000000203",
    "cn": "00000000-0000-0000-0000-000000000206",
    "tr": "00000000-0000-0000-0000-000000000207",
}
_USD_CURRENCY_ID = "00000000-0000-0000-0000-000000000801"
# The demo FX source spans these months so the «Периоды» filter has real values.
_DEMO_RATE_YEARS = (2025, 2026, 2027)

# (key, shortname, fullname, alpha2, alpha3, sng, ts, brics, eu).
COUNTRY_ROWS: tuple[tuple[str, str, str, str, str, bool, bool, bool, bool], ...] = (
    ("ru", "Россия", "Российская Федерация", "RU", "RUS", False, False, True, False),
    ("by", "Беларусь", "Республика Беларусь", "BY", "BLR", True, True, False, False),
    ("kz", "Казахстан", "Республика Казахстан", "KZ", "KAZ", True, True, False, False),
    ("de", "Германия", "Федеративная Республика Германия", "DE", "DEU", False, False, False, True),
    ("cn", "Китай", "Китайская Народная Республика", "CN", "CHN", False, False, True, False),
    ("tr", "Турция", "Турецкая Республика", "TR", "TUR", False, False, False, False),
)
_ORG_IDS = {
    "bsk": "00000000-0000-0000-0000-000000000101",
    "soda": "00000000-0000-0000-0000-000000000102",
    "azot": "00000000-0000-0000-0000-000000000104",
}
_TRANSPORT_IDS = {
    "auto": "00000000-0000-0000-0000-000000000301",
    "rail": "00000000-0000-0000-0000-000000000302",
    "sea": "00000000-0000-0000-0000-000000000303",
}
_VEHICLE_IDS = {
    "tent": "00000000-0000-0000-0000-000000000401",
    "reefer": "00000000-0000-0000-0000-000000000402",
    "gondola": "00000000-0000-0000-0000-000000000403",
}
# «Мэппинги» reads the same external schema; these two tables are absent from
# a developer's database, so the fixture creates demo versions as well.
_PRODUCT_GROUP_IDS = {
    "ammonia": "00000000-0000-0000-0000-000000000501",
    "urea": "00000000-0000-0000-0000-000000000502",
    "soda": "00000000-0000-0000-0000-000000000503",
}
_UOM_IDS = {
    "kg": "00000000-0000-0000-0000-000000000605",
    "ton": "00000000-0000-0000-0000-000000000601",
    "piece": "00000000-0000-0000-0000-000000000602",
    "cubic": "00000000-0000-0000-0000-000000000603",
}
_PRODUCT_IDS = {
    "ammonia_ton": "00000000-0000-0000-0000-000000000701",
    "ammonia_piece": "00000000-0000-0000-0000-000000000702",
    "urea_ton": "00000000-0000-0000-0000-000000000703",
    "soda_ton": "00000000-0000-0000-0000-000000000704",
}
_DISTRICT_IDS = {
    "cfo": "00000000-0000-0000-0000-000000000901",
    "pfo": "00000000-0000-0000-0000-000000000902",
}
_REGION_IDS = {
    "moscow": "00000000-0000-0000-0000-000000000911",
    "mosobl": "00000000-0000-0000-0000-000000000912",
    "tatarstan": "00000000-0000-0000-0000-000000000913",
}
_ROUTEPOINT_TYPE_IDS = {
    "station": "00000000-0000-0000-0000-000000000921",
    "port": "00000000-0000-0000-0000-000000000922",
    "terminal": "00000000-0000-0000-0000-000000000923",
}
_ROUTEPOINT_IDS = {
    "moscow_station": "00000000-0000-0000-0000-000000000931",
    "spb_port": "00000000-0000-0000-0000-000000000932",
    "minsk_terminal": "00000000-0000-0000-0000-000000000933",
}
_PRODUCT_PAIRS = (
    ("ammonia", "ton", "001-001", "ammonia_ton"),
    ("ammonia", "piece", "001-002", "ammonia_piece"),
    ("urea", "ton", "002-001", "urea_ton"),
    ("soda", "ton", "003-001", "soda_ton"),
)
_GROUP_NAMES = {"ammonia": "Аммиак", "urea": "Карбамид", "soda": "Сода кальцинированная"}
_UOM_NAMES = {"ton": "т", "piece": "шт", "cubic": "м³"}
_CURRENCY_RATES_DDL = """
    CREATE TABLE IF NOT EXISTS "{schema}".planning_currency_rates (
        month date NOT NULL,
        currency_id uuid NOT NULL,
        rate numeric(18, 4) NOT NULL,
        PRIMARY KEY (month, currency_id)
    )
"""


def _demo_rows(schema: str) -> tuple[tuple[str, dict[str, object]], ...]:
    """Return the demo inserts, each idempotent on its fixed id."""
    orgs = (
        ("bsk", "БСК", "0200000001"),
        ("soda", "Сода", "0200000002"),
        ("azot", "Азот", "0200000003"),
    )
    transports = (
        ("auto", "auto", "Автомобильный", "Автомобильный транспорт"),
        ("rail", "rail", "Железнодорожный", "Железнодорожный транспорт"),
        ("sea", "sea", "Морской", "Морской транспорт"),
    )
    vehicles = (("tent", "Тент"), ("reefer", "Рефрижератор"), ("gondola", "Полувагон"))
    # «Морской» deliberately has NO mappings: «Ставки» must allow an empty
    # vehicle type exactly there.
    mappings = (("auto", "tent"), ("auto", "reefer"), ("rail", "gondola"))
    statements: list[tuple[str, dict[str, object]]] = []
    country_sql = f"""
        INSERT INTO "{schema}".countries (id, shortname, fullname, alpha2, alpha3, sng, ts, brics, eu)
        VALUES (:id, :shortname, :fullname, :alpha2, :alpha3, :sng, :ts, :brics, :eu)
        ON CONFLICT (id) DO NOTHING
    """
    for key, shortname, fullname, alpha2, alpha3, sng, ts, brics, eu in COUNTRY_ROWS:
        statements.append(
            (
                country_sql,
                {
                    "id": _COUNTRY_IDS[key],
                    "shortname": shortname,
                    "fullname": fullname,
                    "alpha2": alpha2,
                    "alpha3": alpha3,
                    "sng": sng,
                    "ts": ts,
                    "brics": brics,
                    "eu": eu,
                },
            )
        )
    branch_id = "00000000-0000-0000-0000-000000000901"
    statements.append(
        (
            f'INSERT INTO "{schema}".org_branches (id, name) VALUES (:id, :name)',
            {"id": branch_id, "name": "Демонстрационный филиал"},
        )
    )
    org_sql = f"""
        INSERT INTO "{schema}".orgs
            (id, org_branch_id, shortname, fullname, inn, prefix_en, prefix_ru)
        VALUES (:id, :branch, :shortname, :fullname, :inn, :prefix_en, :prefix_ru)
        ON CONFLICT (id) DO NOTHING
    """
    for key, prefix, inn in orgs:
        statements.append(
            (
                org_sql,
                {
                    "id": _ORG_IDS[key],
                    "branch": branch_id,
                    "shortname": prefix,
                    "fullname": f"АО «{prefix}»",
                    "inn": inn,
                    "prefix_en": prefix.upper(),
                    "prefix_ru": prefix,
                },
            )
        )
    transport_sql = f"""
        INSERT INTO "{schema}".transport_types (id, code, shortname, fullname)
        VALUES (:id, :code, :shortname, :fullname)
        ON CONFLICT (id) DO NOTHING
    """
    for key, code, shortname, fullname in transports:
        statements.append(
            (
                transport_sql,
                {
                    "id": _TRANSPORT_IDS[key],
                    "code": code,
                    "shortname": shortname,
                    "fullname": fullname,
                },
            )
        )
    vehicle_sql = f"""
        INSERT INTO "{schema}".vehicle_types (id, "name") VALUES (:id, :name)
        ON CONFLICT (id) DO NOTHING
    """
    for key, name in vehicles:
        statements.append((vehicle_sql, {"id": _VEHICLE_IDS[key], "name": name}))
    mapping_sql = f"""
        INSERT INTO "{schema}".transport_types_vehicle_types
            (transport_type_id, vehicle_type_id)
        VALUES (:transport_type_id, :vehicle_type_id)
        ON CONFLICT DO NOTHING
    """
    for transport, vehicle in mappings:
        statements.append(
            (
                mapping_sql,
                {
                    "transport_type_id": _TRANSPORT_IDS[transport],
                    "vehicle_type_id": _VEHICLE_IDS[vehicle],
                },
            )
        )
    group_sql = f"""
        INSERT INTO "{schema}".product_groups (id, code, name, is_hazardous, tariff_nomenclature, parent_id)
        VALUES (:id, :code, :name, :is_hazardous, :tariff_nomenclature, :parent_id)
        ON CONFLICT (id) DO NOTHING
    """
    for key, code, name, hazardous, tariff_nomenclature, parent in (
        ("ammonia", "001", "Аммиак", False, "2111", None),
        ("urea", "002", "Карбамид", False, "2112", "ammonia"),
        ("soda", "003", "Сода кальцинированная", True, "2113", None),
    ):
        statements.append(
            (
                group_sql,
                {
                    "id": _PRODUCT_GROUP_IDS[key],
                    "code": code,
                    "name": name,
                    "is_hazardous": hazardous,
                    "tariff_nomenclature": tariff_nomenclature,
                    "parent_id": _PRODUCT_GROUP_IDS[parent] if parent else None,
                },
            )
        )
    district_sql = f"""
        INSERT INTO "{schema}".districts (id, shortname, fullname)
        VALUES (:id, :shortname, :fullname)
        ON CONFLICT (id) DO NOTHING
    """
    for key, shortname, fullname in (
        ("cfo", "ЦФО", "Центральный федеральный округ"),
        ("pfo", "ПФО", "Приволжский федеральный округ"),
    ):
        statements.append(
            (
                district_sql,
                {"id": _DISTRICT_IDS[key], "shortname": shortname, "fullname": fullname},
            )
        )
    region_sql = f"""
        INSERT INTO "{schema}".regions (id, code, shortname, fullname, district_id)
        VALUES (:id, :code, :shortname, :fullname, :district_id)
        ON CONFLICT (id) DO NOTHING
    """
    for key, code, shortname, fullname, district in (
        ("moscow", "001", "Москва", "г. Москва", "cfo"),
        ("mosobl", "002", "Московская область", "Московская область", "cfo"),
        ("tatarstan", "012", "Республика Татарстан", "Республика Татарстан", "pfo"),
    ):
        statements.append(
            (
                region_sql,
                {
                    "id": _REGION_IDS[key],
                    "code": code,
                    "shortname": shortname,
                    "fullname": fullname,
                    "district_id": _DISTRICT_IDS[district],
                },
            )
        )
    routepoint_type_sql = f"""
        INSERT INTO "{schema}".routepoint_types (id, name)
        VALUES (:id, :name)
        ON CONFLICT (id) DO NOTHING
    """
    for key, name in (
        ("station", "Станция"),
        ("port", "Порт"),
        ("terminal", "Терминал"),
    ):
        statements.append((routepoint_type_sql, {"id": _ROUTEPOINT_TYPE_IDS[key], "name": name}))
    routepoint_sql = f"""
        INSERT INTO "{schema}".routepoints (
            id, name, code, routepoint_type_id, country_id, region_id,
            city, city_district, settlement, station, port, street, building, address
        )
        VALUES (
            :id, :name, :code, :routepoint_type_id, :country_id, :region_id,
            :city, :city_district, :settlement, :station, :port, :street, :building, :address
        )
        ON CONFLICT (id) DO NOTHING
    """
    for (
        key,
        name,
        code,
        point_type,
        _transport,
        country,
        region,
        city,
        city_district,
        settlement,
        station,
        port,
        address,
    ) in (
        (
            "moscow_station",
            "Москва, станция",
            "770000",
            "station",
            "rail",
            "ru",
            "moscow",
            "Москва",
            "",
            "",
            "Москва-Пассажирская",
            "",
            "",
        ),
        (
            "spb_port",
            "Санкт-Петербург, порт",
            "780000",
            "port",
            "sea",
            "ru",
            None,
            "Санкт-Петербург",
            "",
            "",
            "",
            "Большой порт Санкт-Петербург",
            "",
        ),
        (
            "minsk_terminal",
            "Минск, терминал",
            "",
            "terminal",
            "auto",
            "by",
            None,
            "Минск",
            "",
            "",
            "",
            "",
            "ул. Ленина, 1",
        ),
    ):
        statements.append(
            (
                routepoint_sql,
                {
                    "id": _ROUTEPOINT_IDS[key],
                    "name": name,
                    "code": code or None,
                    "routepoint_type_id": _ROUTEPOINT_TYPE_IDS[point_type],
                    "transport_type_id": _TRANSPORT_IDS[transport],
                    "country_id": _COUNTRY_IDS[country],
                    "region_id": _REGION_IDS[region] if region else None,
                    "city": city,
                    "city_district": city_district,
                    "settlement": settlement,
                    "station": station,
                    "port": port,
                    "street": "Ленина" if key == "minsk_terminal" else None,
                    "building": "1" if key == "minsk_terminal" else None,
                    "address": address or None,
                },
            )
        )
    uom_sql = f"""
        INSERT INTO "{schema}".uom (id, code, shortname, fullname, parent_id, conv_coeff)
        VALUES (:id, :code, :shortname, :fullname, :parent_id, :conv_coeff)
        ON CONFLICT (id) DO NOTHING
    """
    for key, code, shortname, fullname in (
        ("ton", "168", "т", "Тонна"),
        ("piece", "796", "шт", "Штука"),
        ("cubic", "113", "м³", "Кубический метр"),
        ("kg", "166", "кг", "Килограмм"),
    ):
        statements.append(
            (
                uom_sql,
                {
                    "id": _UOM_IDS[key],
                    "parent_id": _UOM_IDS["ton"] if key == "kg" else None,
                    "conv_coeff": Decimal("0.001") if key == "kg" else None,
                    "code": code,
                    "shortname": shortname,
                    "fullname": fullname,
                },
            )
        )
    packaging_id = "00000000-0000-0000-0000-000000000906"
    statements.append(
        (
            f'INSERT INTO "{schema}".packaging (id, code, name, uom_id) VALUES (:id, :code, :name, :uom_id)',
            {"id": packaging_id, "code": "DEMO-BAG", "name": "Мешок", "uom_id": _UOM_IDS["kg"]},
        )
    )
    product_sql = f"""
        INSERT INTO "{schema}".products (id, product_group_id, uom_id, packaging_id, code, shortname, fullname)
        VALUES (:id, :product_group_id, :uom_id, :packaging_id, :code, :fullname, :fullname)
        ON CONFLICT (id) DO NOTHING
    """
    for group, uom, code, product_key in _PRODUCT_PAIRS:
        fullname = f"{_GROUP_NAMES[group]}, {_UOM_NAMES[uom]}"
        statements.append(
            (
                product_sql,
                {
                    "id": _PRODUCT_IDS[product_key],
                    "product_group_id": _PRODUCT_GROUP_IDS[group],
                    "uom_id": _UOM_IDS["kg"] if product_key == _PRODUCT_PAIRS[0][3] else _UOM_IDS[uom],
                    "packaging_id": packaging_id if product_key == _PRODUCT_PAIRS[1][3] else None,
                    "code": code,
                    "fullname": fullname,
                },
            )
        )
    statements.append(
        (
            (
                f"""INSERT INTO "{schema}".currencies (id, str_code, num_code, fullname) VALUES (:id, :code, '840', 'Доллар США') ON CONFLICT (id) DO NOTHING"""
            ),
            {"id": _USD_CURRENCY_ID, "code": "USD"},
        )
    )
    return tuple(statements)


async def _seed_currency_rates(conn: AsyncConnection, raw_schema: str) -> None:
    """Insert the demo USD rates into an absent-or-empty raw source only."""
    namespace = quote_schema(raw_schema)
    await conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {namespace}"))
    await conn.execute(text(_CURRENCY_RATES_DDL.format(schema=raw_schema)))
    if await conn.scalar(text(f"SELECT EXISTS (SELECT 1 FROM {namespace}.planning_currency_rates)")):
        return
    for year in _DEMO_RATE_YEARS:
        for month in range(1, 13):
            period = date(year, month, 1)
            await conn.execute(
                text(
                    f'INSERT INTO "{raw_schema}".planning_currency_rates (month, currency_id, rate) '
                    "SELECT :month, :currency_id, :rate "
                    "WHERE NOT EXISTS (SELECT 1 FROM "
                    f'"{raw_schema}".planning_currency_rates WHERE month = :month AND currency_id = :currency_id)'
                ),
                {"month": period, "currency_id": _USD_CURRENCY_ID, "rate": Decimal("83.9000")},
            )


async def async_main() -> int:
    settings = get_settings()
    inserted = 0
    try:
        async with async_engine.begin() as conn:
            for schema in dict.fromkeys((settings.logistics_dict_schema, settings.mappings_dict_schema)):
                quote_schema(schema)
                existing = await conn.scalar(
                    text("SELECT EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = :schema)"),
                    {"schema": schema},
                )
                if existing:
                    continue
                await create_external_dict(conn, schema)
                for statement, params in _demo_rows(schema):
                    result = await conn.execute(text(statement), params)
                    inserted += result.rowcount or 0
            await _seed_currency_rates(conn, settings.logistics_raw_schema)
        return inserted
    finally:
        await async_engine.dispose()


def main() -> None:
    """Parse the confirmation flag and seed the demo dictionaries."""
    parser = argparse.ArgumentParser(description="Демонстрационные справочники «Логистики» для локальной разработки.")
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Подтвердить создание демонстрационных таблиц во внешней схеме.",
    )
    arguments = parser.parse_args()
    if not arguments.yes:
        message = (
            "Скрипт создаёт ДЕМОНСТРАЦИОННЫЕ таблицы во внешней схеме справочников "
            "и предназначен только для локальной разработки. Запустите с --yes "
            "(или через `just seed-dev-dict`), если это ваш локальный Postgres."
        )
        raise SystemExit(message)
    settings = get_settings()
    schema = settings.logistics_dict_schema
    if make_url(settings.sqlalchemy_database_url).host not in {
        "localhost",
        "127.0.0.1",
        "::1",
        "postgres",
        "host.docker.internal",
    }:
        message = "Демонстрационные справочники разрешены только на локальной базе."
        raise SystemExit(message)
    inserted = asyncio.run(async_main())
    print(
        f"Демонстрационные справочники в схеме {schema} готовы: "
        f"добавлено строк={inserted}. "
        "Перед загрузкой настоящих дампов эти таблицы нужно удалить."
    )


if __name__ == "__main__":
    main()
