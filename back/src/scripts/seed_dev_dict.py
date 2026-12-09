"""
Create a DEVELOPMENT fixture of the corporate `dict` schema.

⚠️ This is NOT part of the application contract. The corporate dictionaries
belong to another system: no migration creates them and no seeder writes them.
This script exists only because a developer's database usually has no `dict`
data, and «Ставки» cannot run without it (the main table references those
tables by FOREIGN KEY — migration 0035 needs them, and every rates request
resolves its labels there).

What it does, in ONE transaction, against `LOGISTICS_DICT_SCHEMA` (default
`dict`):

- creates the tables the application reads, ONLY IF THEY DO NOT EXIST
  (`countries`, `orgs`, `transport_types`, `vehicle_types`,
  `transport_types_vehicle_types`, `currencies` for «Логистика», plus
  `product_groups`, `uom` and `products` for «Мэппинги»), and the USD rate
  source `planning_currency_rates` in `LOGISTICS_RAW_SCHEMA`;
- inserts a small demo set with FIXED UUIDs and `ON CONFLICT DO NOTHING`.

It never drops or deletes anything. Columns the readers gained since the
fixture was introduced are added with `ADD COLUMN IF NOT EXISTS` (so an older
local `dict` keeps working); an existing corporate table is otherwise left
untouched and its column set must match what the readers select. If the fixture
created a table and the real dumps are loaded later, the dump needs the fixture
table dropped first (the operator's call — this script will not do it).

Usage: `just seed-dev-dict` (which passes `--yes`).
"""

# ruff: noqa: S608 — every interpolated identifier is a validated schema name.

import argparse
import asyncio
import re
from datetime import date
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from src.config import get_settings
from src.database import async_engine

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
_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")

_COUNTRIES_DDL = """
    CREATE TABLE IF NOT EXISTS "{schema}".countries (
        id uuid PRIMARY KEY,
        shortname text NOT NULL,
        fullname text NULL,
        alpha2 text NULL,
        alpha3 text NULL,
        sng boolean NULL,
        ts boolean NULL,
        brics boolean NULL,
        eu boolean NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NULL,
        deleted_at timestamptz NULL
    )
"""
_ORGS_DDL = """
    CREATE TABLE IF NOT EXISTS "{schema}".orgs (
        id uuid PRIMARY KEY,
        branch text NOT NULL,
        shortname text NOT NULL,
        fullname text NOT NULL,
        inn text NOT NULL,
        prefix_en text NOT NULL,
        prefix_ru text NOT NULL,
        directum_rx_code text NULL,
        org_type text NOT NULL,
        entry_date date NULL,
        exit_date date NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NULL,
        deleted_at timestamptz NULL
    )
"""
_TRANSPORT_TYPES_DDL = """
    CREATE TABLE IF NOT EXISTS "{schema}".transport_types (
        id uuid PRIMARY KEY,
        code text NOT NULL UNIQUE,
        shortname text NOT NULL UNIQUE,
        fullname text NOT NULL UNIQUE,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NULL,
        deleted_at timestamptz NULL
    )
"""
_VEHICLE_TYPES_DDL = """
    CREATE TABLE IF NOT EXISTS "{schema}".vehicle_types (
        id uuid PRIMARY KEY,
        "name" text NOT NULL UNIQUE,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NULL,
        deleted_at timestamptz NULL
    )
"""
_MAPPINGS_DDL = """
    CREATE TABLE IF NOT EXISTS "{schema}".transport_types_vehicle_types (
        transport_type_id uuid NOT NULL REFERENCES "{schema}".transport_types (id),
        vehicle_type_id uuid NOT NULL REFERENCES "{schema}".vehicle_types (id),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NULL,
        deleted_at timestamptz NULL,
        PRIMARY KEY (transport_type_id, vehicle_type_id)
    )
"""
_PRODUCT_GROUPS_DDL = """
    CREATE TABLE IF NOT EXISTS "{schema}".product_groups (
        id uuid PRIMARY KEY,
        code text NOT NULL UNIQUE,
        name text NOT NULL UNIQUE,
        is_hazardous boolean NOT NULL DEFAULT false,
        tariff_nomenclature char(6) NOT NULL DEFAULT '',
        parent_id uuid NULL REFERENCES "{schema}".product_groups (id),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NULL,
        deleted_at timestamptz NULL
    )
"""
_DISTRICTS_DDL = """
    CREATE TABLE IF NOT EXISTS "{schema}".districts (
        id uuid PRIMARY KEY,
        shortname text NOT NULL,
        fullname text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NULL,
        deleted_at timestamptz NULL
    )
"""
_REGIONS_DDL = """
    CREATE TABLE IF NOT EXISTS "{schema}".regions (
        id uuid PRIMARY KEY,
        code char(3) NOT NULL,
        shortname text NOT NULL,
        fullname text NOT NULL,
        district_id uuid NULL REFERENCES "{schema}".districts (id),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NULL,
        deleted_at timestamptz NULL
    )
"""
_ROUTEPOINT_TYPES_DDL = """
    CREATE TABLE IF NOT EXISTS "{schema}".routepoint_types (
        id uuid PRIMARY KEY,
        name text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NULL,
        deleted_at timestamptz NULL
    )
"""
_ROUTEPOINTS_DDL = """
    CREATE TABLE IF NOT EXISTS "{schema}".routepoints (
        id uuid PRIMARY KEY,
        name text NOT NULL,
        code text NOT NULL DEFAULT '',
        routepoint_type_id uuid NULL REFERENCES "{schema}".routepoint_types (id),
        transport_type_id uuid NULL REFERENCES "{schema}".transport_types (id),
        country_id uuid NULL REFERENCES "{schema}".countries (id),
        region_id uuid NULL REFERENCES "{schema}".regions (id),
        city text NULL,
        city_district text NULL,
        settlement text NULL,
        station text NULL,
        port text NULL,
        address text NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NULL,
        deleted_at timestamptz NULL
    )
"""
_CURRENCIES_DDL = """
    CREATE TABLE IF NOT EXISTS "{schema}".currencies (
        id uuid PRIMARY KEY,
        str_code text NOT NULL UNIQUE
    )
"""
# The corporate dump's FX source. It lives in `LOGISTICS_RAW_SCHEMA`, which is
# separate from the dictionary schema; the demo fixture creates it only when
# absent and never writes to an existing operator-loaded table.
_CURRENCY_RATES_DDL = """
    CREATE TABLE IF NOT EXISTS "{schema}".planning_currency_rates (
        month date NOT NULL,
        currency_id uuid NOT NULL,
        rate numeric(18, 4) NOT NULL,
        PRIMARY KEY (month, currency_id)
    )
"""
_UOM_DDL = """
    CREATE TABLE IF NOT EXISTS "{schema}".uom (
        id uuid PRIMARY KEY,
        code varchar(3) NOT NULL,
        shortname text NOT NULL UNIQUE,
        fullname text NOT NULL,
        parent_id uuid NULL REFERENCES "{schema}".uom (id),
        conv_coeff numeric(9,9) NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NULL,
        deleted_at timestamptz NULL
    )
"""
# A product group → unit dependency matrix, read by «Мэппинги». The pair is the
# key: a group may offer several units, but a unit not listed here is invalid.
_PRODUCTS_DDL = """
    CREATE TABLE IF NOT EXISTS "{schema}".products (
        id uuid NOT NULL,
        product_group_id uuid NOT NULL REFERENCES "{schema}".product_groups (id),
        uom_id uuid NOT NULL REFERENCES "{schema}".uom (id),
        code text NOT NULL,
        fullname text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NULL,
        deleted_at timestamptz NULL,
        PRIMARY KEY (id),
        UNIQUE (product_group_id, uom_id)
    )
"""


def _ddl(schema: str) -> tuple[str, ...]:
    """Build the create-if-missing statements, parents first (no FKs on `orgs`)."""
    return (
        _COUNTRIES_DDL.format(schema=schema),
        _ORGS_DDL.format(schema=schema),
        _TRANSPORT_TYPES_DDL.format(schema=schema),
        _VEHICLE_TYPES_DDL.format(schema=schema),
        _MAPPINGS_DDL.format(schema=schema),
        _DISTRICTS_DDL.format(schema=schema),
        _REGIONS_DDL.format(schema=schema),
        _ROUTEPOINT_TYPES_DDL.format(schema=schema),
        _ROUTEPOINTS_DDL.format(schema=schema),
        _PRODUCT_GROUPS_DDL.format(schema=schema),
        _CURRENCIES_DDL.format(schema=schema),
        _UOM_DDL.format(schema=schema),
        _PRODUCTS_DDL.format(schema=schema),
    )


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
    org_sql = f"""
        INSERT INTO "{schema}".orgs
            (id, branch, shortname, fullname, inn, prefix_en, prefix_ru, org_type)
        VALUES (:id, :branch, :shortname, :fullname, :inn, :prefix_en, :prefix_ru, :org_type)
        ON CONFLICT (id) DO NOTHING
    """
    for key, prefix, inn in orgs:
        statements.append(
            (
                org_sql,
                {
                    "id": _ORG_IDS[key],
                    "branch": "Демонстрационный филиал",
                    "shortname": prefix,
                    "fullname": f"АО «{prefix}»",
                    "inn": inn,
                    "prefix_en": prefix.upper(),
                    "prefix_ru": prefix,
                    "org_type": "ДЗО",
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
            id, name, code, routepoint_type_id, transport_type_id, country_id, region_id,
            city, city_district, settlement, station, port, address
        )
        VALUES (
            :id, :name, :code, :routepoint_type_id, :transport_type_id, :country_id, :region_id,
            :city, :city_district, :settlement, :station, :port, :address
        )
        ON CONFLICT (id) DO NOTHING
    """
    for (
        key,
        name,
        code,
        point_type,
        transport,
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
                    "code": code,
                    "routepoint_type_id": _ROUTEPOINT_TYPE_IDS[point_type],
                    "transport_type_id": _TRANSPORT_IDS[transport],
                    "country_id": _COUNTRY_IDS[country],
                    "region_id": _REGION_IDS[region] if region else None,
                    "city": city,
                    "city_district": city_district,
                    "settlement": settlement,
                    "station": station,
                    "port": port,
                    "address": address,
                },
            )
        )
    uom_sql = f"""
        INSERT INTO "{schema}".uom (id, code, shortname, fullname)
        VALUES (:id, :code, :shortname, :fullname)
        ON CONFLICT (id) DO NOTHING
    """
    for key, code, shortname, fullname in (
        ("ton", "ТОН", "т", "Тонна"),
        ("piece", "ШТК", "шт", "Штука"),
        ("cubic", "М3К", "м³", "Кубический метр"),
    ):
        statements.append(
            (
                uom_sql,
                {
                    "id": _UOM_IDS[key],
                    "code": code,
                    "shortname": shortname,
                    "fullname": fullname,
                },
            )
        )
    product_sql = f"""
        INSERT INTO "{schema}".products (id, product_group_id, uom_id, code, fullname)
        VALUES (:id, :product_group_id, :uom_id, :code, :fullname)
        ON CONFLICT (product_group_id, uom_id) DO NOTHING
    """
    for group, uom, code, product_key in _PRODUCT_PAIRS:
        fullname = f"{_GROUP_NAMES[group]}, {_UOM_NAMES[uom]}"
        statements.append(
            (
                product_sql,
                {
                    "id": _PRODUCT_IDS[product_key],
                    "product_group_id": _PRODUCT_GROUP_IDS[group],
                    "uom_id": _UOM_IDS[uom],
                    "code": code,
                    "fullname": fullname,
                },
            )
        )
    statements.append(
        (
            (f'INSERT INTO "{schema}".currencies (id, str_code) VALUES (:id, :code) ON CONFLICT (id) DO NOTHING'),
            {"id": _USD_CURRENCY_ID, "code": "USD"},
        )
    )
    return tuple(statements)


async def _seed_currency_rates(conn: AsyncConnection, raw_schema: str) -> None:
    """Insert the demo USD rates into an absent-or-empty raw source only."""
    if _IDENTIFIER.fullmatch(raw_schema) is None:
        message = f"Недопустимое имя схемы: {raw_schema}"
        raise ValueError(message)
    await conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{raw_schema}"'))
    await conn.execute(text(_CURRENCY_RATES_DDL.format(schema=raw_schema)))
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


async def run(schema: str) -> dict[str, int]:
    """Create the missing fixture tables and insert the demo rows."""
    if _IDENTIFIER.fullmatch(schema) is None:
        message = f"Недопустимое имя схемы: {schema}"
        raise ValueError(message)
    inserted = 0
    async with async_engine.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
        for statement in _ddl(schema):
            await conn.execute(text(statement))
        # An older corporate fixture may already have these tables with a
        # narrower shape; upgrade in place instead of dropping demo rows.
        await conn.execute(text(f'ALTER TABLE "{schema}".regions ADD COLUMN IF NOT EXISTS district_id uuid'))
        for column, column_type in (
            ("code", "text DEFAULT ''"),
            ("routepoint_type_id", "uuid"),
            ("transport_type_id", "uuid"),
            ("country_id", "uuid"),
            ("region_id", "uuid"),
            ("city", "text"),
            ("city_district", "text"),
            ("settlement", "text"),
            ("station", "text"),
            ("port", "text"),
            ("address", "text"),
        ):
            await conn.execute(
                text(f'ALTER TABLE "{schema}".routepoints ADD COLUMN IF NOT EXISTS {column} {column_type}')
            )
        # A table created by an older fixture may already exist without `code`;
        # add it in place (dev/CI only) so the app's reader works after an
        # upgrade without dropping the operator's demo rows.
        await conn.execute(text(f'ALTER TABLE "{schema}".product_groups ADD COLUMN IF NOT EXISTS code text'))
        await conn.execute(text(f'ALTER TABLE "{schema}".product_groups ADD COLUMN IF NOT EXISTS parent_id uuid'))
        await conn.execute(
            text(f'ALTER TABLE "{schema}".product_groups ADD COLUMN IF NOT EXISTS is_hazardous boolean DEFAULT false')
        )
        await conn.execute(
            text(
                f'ALTER TABLE "{schema}".product_groups '
                "ADD COLUMN IF NOT EXISTS tariff_nomenclature char(6) DEFAULT ''"
            )
        )
        # An older fixture may still carry `tariff_class`: keep its values
        # instead of turning the demo «ЕТСНГ» cells blank after an upgrade.
        legacy_tariff = await conn.scalar(
            text(
                "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = :schema AND table_name = 'product_groups' "
                "AND column_name = 'tariff_class')"
            ).bindparams(schema=schema)
        )
        if legacy_tariff:
            await conn.execute(
                text(
                    f'UPDATE "{schema}".product_groups SET tariff_nomenclature = left(tariff_class, 6) '
                    "WHERE btrim(tariff_nomenclature) = ''"
                )
            )
        for key, _code, _name, hazardous, tariff_nomenclature, _parent in (
            ("ammonia", "001", "Аммиак", False, "2111", None),
            ("urea", "002", "Карбамид", False, "2112", "ammonia"),
            ("soda", "003", "Сода кальцинированная", True, "2113", None),
        ):
            await conn.execute(
                text(
                    f'UPDATE "{schema}".product_groups SET is_hazardous = :hazardous, '
                    "tariff_nomenclature = :tariff_nomenclature "
                    "WHERE id = :id AND btrim(tariff_nomenclature) = ''"
                ),
                {
                    "id": _PRODUCT_GROUP_IDS[key],
                    "hazardous": hazardous,
                    "tariff_nomenclature": tariff_nomenclature,
                },
            )
        # The unit dictionary gained code/fullname in the corporate schema too,
        # and later the self-reference and the conversion coefficient.
        await conn.execute(text(f'ALTER TABLE "{schema}".uom ADD COLUMN IF NOT EXISTS code varchar(3)'))
        await conn.execute(text(f'ALTER TABLE "{schema}".uom ADD COLUMN IF NOT EXISTS fullname text'))
        await conn.execute(text(f'ALTER TABLE "{schema}".uom ADD COLUMN IF NOT EXISTS parent_id uuid'))
        await conn.execute(text(f'ALTER TABLE "{schema}".uom ADD COLUMN IF NOT EXISTS conv_coeff numeric(9,9)'))
        # The country card gained the full name, ISO alpha-3 code and three
        # more membership flags; upgrade an older fixture and backfill its rows.
        for column in ("fullname", "alpha3"):
            await conn.execute(text(f'ALTER TABLE "{schema}".countries ADD COLUMN IF NOT EXISTS {column} text'))
        for column in ("sng", "ts", "brics", "eu"):
            await conn.execute(text(f'ALTER TABLE "{schema}".countries ADD COLUMN IF NOT EXISTS {column} boolean'))
        for key, _shortname, fullname, _alpha2, alpha3, sng, ts, brics, eu in COUNTRY_ROWS:
            await conn.execute(
                text(
                    f'UPDATE "{schema}".countries SET fullname = :fullname, alpha3 = :alpha3, '
                    "sng = :sng, ts = :ts, brics = :brics, eu = :eu "
                    "WHERE id = :id AND fullname IS NULL"
                ),
                {
                    "id": _COUNTRY_IDS[key],
                    "fullname": fullname,
                    "alpha3": alpha3,
                    "sng": sng,
                    "ts": ts,
                    "brics": brics,
                    "eu": eu,
                },
            )
        for key, code, _shortname, fullname in (
            ("ton", "ТОН", "т", "Тонна"),
            ("piece", "ШТК", "шт", "Штука"),
            ("cubic", "М3К", "м³", "Кубический метр"),
        ):
            await conn.execute(
                text(f'UPDATE "{schema}".uom SET code = :code, fullname = :fullname WHERE id = :id AND code IS NULL'),
                {"id": _UOM_IDS[key], "code": code, "fullname": fullname},
            )
        # Keep the hierarchy visible in the demo data: «м³» is a derived unit
        # of «т» with a 0.001 conversion factor. The WHERE keeps a corporate
        # fixture's own parent/coefficient untouched.
        await conn.execute(
            text(
                f'UPDATE "{schema}".uom SET parent_id = :parent_id, conv_coeff = 0.001000000 '
                "WHERE id = :id AND parent_id IS NULL"
            ),
            {"parent_id": _UOM_IDS["ton"], "id": _UOM_IDS["cubic"]},
        )
        # Same upgrade path for the products catalog: older fixtures only had
        # the (group, unit) pair, so add the display columns and backfill them.
        await conn.execute(text(f'ALTER TABLE "{schema}".products ADD COLUMN IF NOT EXISTS code text'))
        await conn.execute(text(f'ALTER TABLE "{schema}".products ADD COLUMN IF NOT EXISTS fullname text'))
        await conn.execute(text(f'ALTER TABLE "{schema}".products ADD COLUMN IF NOT EXISTS id uuid'))
        for group_key, uom_key, code, product_key in _PRODUCT_PAIRS:
            await conn.execute(
                text(
                    f'UPDATE "{schema}".products SET id = :id, code = :code, fullname = :fullname '
                    "WHERE id IS NULL AND product_group_id = :group_id AND uom_id = :uom_id"
                ),
                {
                    "id": _PRODUCT_IDS[product_key],
                    "code": code,
                    "fullname": f"{_GROUP_NAMES[group_key]}, {_UOM_NAMES[uom_key]}",
                    "group_id": _PRODUCT_GROUP_IDS[group_key],
                    "uom_id": _UOM_IDS[uom_key],
                },
            )
        await conn.execute(text(f'UPDATE "{schema}".products SET id = gen_random_uuid() WHERE id IS NULL'))
        for code, key in (("001", "ammonia"), ("002", "urea"), ("003", "soda")):
            await conn.execute(
                text(f'UPDATE "{schema}".product_groups SET code = :code WHERE id = :id AND code IS NULL'),
                {"code": code, "id": _PRODUCT_GROUP_IDS[key]},
            )
        for statement, params in _demo_rows(schema):
            result = await conn.execute(text(statement), params)
            inserted += result.rowcount or 0
        await _seed_currency_rates(conn, get_settings().logistics_raw_schema)
    return {"inserted": inserted}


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
    result = asyncio.run(run(schema))
    inserted = result["inserted"]
    if settings.mappings_dict_schema != schema:
        # Both projects read the corporate `dict` by default; only seed a
        # second schema when the operator deliberately separated them.
        inserted += asyncio.run(run(settings.mappings_dict_schema))["inserted"]
    print(
        f"Демонстрационные справочники в схеме {schema} готовы: "
        f"добавлено строк={inserted}. "
        "Перед загрузкой настоящих дампов эти таблицы нужно удалить."
    )


if __name__ == "__main__":
    main()
