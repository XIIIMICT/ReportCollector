"""
Read-only access to the corporate logistics dictionaries.

The tables live in the external ``dict`` schema (local fixture: `back/src/external_dict/schema.sql`): countries,
transport types, vehicle types, their mapping, route points, RF subjects and
their districts, organizations and product groups. This module
issues SELECTs only — nothing here (or anywhere else in the project) writes to
that schema, and no migration or seeder creates its tables.

A missing table is not an error: the read model returns a short built-in list
and marks the payload ``source="fallback"`` so the UI can warn that the values
are demo data. An existing but EMPTY table is a real empty dictionary and
returns no rows — the fallback must not hide that state.
"""

import re
from typing import Literal
from uuid import UUID

from sqlalchemy import text
from sqlmodel.ext.asyncio.session import AsyncSession

from src.external_dict import read_organizations

from .constants import (
    COUNTRY_MARKET_ORDER,
    FALLBACK_COUNTRIES,
    FALLBACK_ORG_PREFIXES,
    FALLBACK_PRODUCT_GROUPS,
    FALLBACK_REGIONS,
    FALLBACK_ROUTEPOINTS,
    FALLBACK_TRANSPORT_TYPES,
    LOGISTICS_SOURCE_SCHEMA,
)
from .schemas import (
    LogisticsCountryRowRead,
    LogisticsDictionaryRead,
    LogisticsOrgRowRead,
    LogisticsProductGroupRowRead,
    LogisticsRegionRowRead,
    LogisticsRoutePointRowRead,
    LogisticsTransportRowRead,
)

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _qualified(schema: str, table: str) -> str:
    """Quote a schema-qualified table name (the schema is a trusted constant)."""
    if _IDENTIFIER.fullmatch(schema) is None or _IDENTIFIER.fullmatch(table) is None:
        message = f"Недопустимое имя таблицы: {schema}.{table}"
        raise ValueError(message)
    return f'"{schema}"."{table}"'


# Public alias for the other logistics read models (the rates table lives in the
# app schema but reads the same external dictionaries).
qualified_table = _qualified


async def _relation_exists(session: AsyncSession, table: str) -> bool:
    """Whether ``dict.<table>`` exists; safe when the schema itself is absent."""
    name = f"{LOGISTICS_SOURCE_SCHEMA}.{table}"
    return bool(await session.scalar(text("SELECT to_regclass(:name) IS NOT NULL").bindparams(name=name)))


def _payload[T](rows: list[T], *, external: bool) -> LogisticsDictionaryRead[T]:
    source: Literal["external", "fallback"] = "external" if external else "fallback"
    return LogisticsDictionaryRead[T](source=source, rows=rows)


# ─── Countries ─────────────────────────────────────────────────────────────


def _fallback_countries() -> list[LogisticsCountryRowRead]:
    return [
        LogisticsCountryRowRead(
            id=f"fallback-country:{index}",
            shortname=shortname,
            fullname=fullname,
            alpha2=alpha2,
            alpha3=alpha3,
            sng=sng,
            ts=ts,
            brics=brics,
            eu=eu,
            market=country_market(alpha2, ts, sng),
        )
        for index, (shortname, fullname, alpha2, alpha3, sng, ts, brics, eu) in enumerate(FALLBACK_COUNTRIES, start=1)
    ]


def country_market(alpha2: str | None, ts: bool | None, sng: bool | None) -> Literal["РФ", "БЗ", "ДЗ"]:
    """
    Return the computed «Рынок» of a country.

    RU is the home market («РФ»); a CIS or customs-union member («ts»/«sng») is
    «БЗ»; every other country is «ДЗ». The rule lives in ONE place so the
    external rows and the fallback list cannot disagree.
    """
    if (alpha2 or "").strip().upper() == "RU":
        return "РФ"
    if ts or sng:
        return "БЗ"
    return "ДЗ"


def _sorted_countries(
    rows: list[LogisticsCountryRowRead],
) -> list[LogisticsCountryRowRead]:
    """Group by market (РФ, БЗ, ДЗ), countries alphabetically inside each group."""
    return sorted(rows, key=lambda row: (COUNTRY_MARKET_ORDER[row.market], row.shortname))


async def read_countries(session: AsyncSession) -> LogisticsDictionaryRead[LogisticsCountryRowRead]:
    """Return country short names and their computed market from ``dict.countries``."""
    if not await _relation_exists(session, "countries"):
        return _payload(_sorted_countries(_fallback_countries()), external=False)
    rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            text(
                f"SELECT id, shortname, fullname, alpha2, alpha3, sng, ts, brics, eu "  # noqa: S608 — identifier is whitelisted
                f"FROM {_qualified(LOGISTICS_SOURCE_SCHEMA, 'countries')} "
                "WHERE deleted_at IS NULL ORDER BY shortname"
            )
        )
    ).all()
    return _payload(
        _sorted_countries(
            [
                LogisticsCountryRowRead(
                    id=str(row.id),
                    shortname=row.shortname or "",
                    fullname=row.fullname or "",
                    alpha2=row.alpha2 or "",
                    alpha3=row.alpha3 or "",
                    sng=bool(row.sng),
                    ts=bool(row.ts),
                    brics=bool(row.brics),
                    eu=bool(row.eu),
                    market=country_market(row.alpha2, row.ts, row.sng),
                )
                for row in rows
            ]
        ),
        external=True,
    )


# ─── Transport types × vehicle types ───────────────────────────────────────


def _fallback_transport_rows() -> list[LogisticsTransportRowRead]:
    rows: list[LogisticsTransportRowRead] = []
    for type_index, (transport, vehicles) in enumerate(FALLBACK_TRANSPORT_TYPES, start=1):
        type_id = f"fallback-transport:{type_index}"
        for vehicle_index, vehicle in enumerate(vehicles, start=1):
            rows.append(
                LogisticsTransportRowRead(
                    id=f"{type_id}:{vehicle_index}",
                    transportTypeId=type_id,
                    transportType=transport,
                    vehicleTypeId=None,
                    vehicleType=vehicle,
                )
            )
    return rows


async def read_transport_types(
    session: AsyncSession,
) -> LogisticsDictionaryRead[LogisticsTransportRowRead]:
    """
    Transport types with their vehicle types, sorted type-first then vehicle.

    A transport type without (valid) mappings keeps one row with an empty
    ``vehicleType``; a mapping to a deleted vehicle is ignored.
    """
    tables = ("transport_types", "vehicle_types", "transport_types_vehicle_types")
    for table in tables:
        if not await _relation_exists(session, table):
            return _payload(_fallback_transport_rows(), external=False)
    transport = _qualified(LOGISTICS_SOURCE_SCHEMA, "transport_types")
    vehicle = _qualified(LOGISTICS_SOURCE_SCHEMA, "vehicle_types")
    mapping = _qualified(LOGISTICS_SOURCE_SCHEMA, "transport_types_vehicle_types")
    # The valid pairs are resolved in a subquery, then LEFT JOINed to the
    # transport types: a type whose mappings ALL point at deleted vehicles still
    # keeps one row with an empty vehicle cell, exactly like a type with no
    # mappings at all. Only `deleted_at IS NULL` rows of every table are used.
    rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            text(
                # DISTINCT: the corporate schema has no unique constraint on
                # the mapping pairs, so repeated active pairs would render the
                # same row twice in the grid and in the Excel export.
                f"SELECT DISTINCT t.id AS transport_id, t.shortname AS transport_type, "  # noqa: S608 — identifiers are whitelisted
                f"v.id AS vehicle_id, v.name AS vehicle_type "
                f"FROM {transport} t "
                "LEFT JOIN ("
                f"SELECT m.transport_type_id, m.vehicle_type_id FROM {mapping} m "
                f"JOIN {vehicle} v ON v.id = m.vehicle_type_id AND v.deleted_at IS NULL "
                "WHERE m.deleted_at IS NULL"
                ") mv ON mv.transport_type_id = t.id "
                f"LEFT JOIN {vehicle} v ON v.id = mv.vehicle_type_id "
                "WHERE t.deleted_at IS NULL "
                "ORDER BY t.shortname, v.name"
            )
        )
    ).all()
    # Corporate data can also carry two vehicle cards with the same name but
    # different ids; dedupe the rendered labels as well, not just the SQL rows.
    seen: set[tuple[str, str]] = set()
    result: list[LogisticsTransportRowRead] = []
    for row in rows:
        transport_type = row.transport_type or ""
        vehicle_type = row.vehicle_type or ""
        key = (transport_type, vehicle_type)
        if key in seen:
            continue
        seen.add(key)
        result.append(
            LogisticsTransportRowRead(
                # One vehicle card can be mapped to several transport types. An
                # id made from the VEHICLE alone then repeats across rows, and the
                # export rejects it as a duplicate row id. The pair is unique.
                id=(f"{row.transport_id}:{row.vehicle_id}" if row.vehicle_id is not None else f"{row.transport_id}:"),
                transportTypeId=str(row.transport_id),
                transportType=transport_type,
                vehicleTypeId=str(row.vehicle_id) if row.vehicle_id is not None else None,
                vehicleType=vehicle_type,
            )
        )
    return _payload(result, external=True)


# ─── Organizations ─────────────────────────────────────────────────────────


def _fallback_orgs() -> list[LogisticsOrgRowRead]:
    return [
        LogisticsOrgRowRead(id=f"fallback-org:{index}", prefixRu=prefix)
        for index, prefix in enumerate(FALLBACK_ORG_PREFIXES, start=1)
    ]


async def read_orgs(session: AsyncSession) -> LogisticsDictionaryRead[LogisticsOrgRowRead]:
    """All Russian organization prefixes from ``dict.orgs``."""
    if not await _relation_exists(session, "orgs"):
        return _payload(_fallback_orgs(), external=False)
    rows = await read_organizations(session, LOGISTICS_SOURCE_SCHEMA)
    return _payload(
        [
            LogisticsOrgRowRead(
                id=str(row.id),
                branch=row.branch or "",
                shortname=row.shortname or "",
                fullname=row.fullname or "",
                inn=row.inn or "",
                prefixRu=row.prefix_ru or "",
                prefixEn=row.prefix_en or "",
                entryDate=row.entry_date,
                exitDate=row.exit_date,
                createdAt=row.created_at,
                updatedAt=row.updated_at,
            )
            for row in rows
        ],
        external=True,
    )


async def read_org_labels(session: AsyncSession) -> dict[UUID, tuple[str, object]]:
    """
    Asset labels INCLUDING soft-deleted rows, for the user's asset grants.

    A grant survives the asset's soft deletion (the rates do the same), so the
    label of such a row carries the `deleted_at` marker and the caller renders
    «УДАЛЕНО: …». Missing table → an empty map (the grants then render blank).
    """
    if not await _relation_exists(session, "orgs"):
        return {}
    rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            text(
                f"SELECT id, prefix_ru, deleted_at FROM {_qualified(LOGISTICS_SOURCE_SCHEMA, 'orgs')}"  # noqa: S608 — identifier is whitelisted
            )
        )
    ).all()
    return {row.id: (row.prefix_ru, row.deleted_at) for row in rows}


# ─── Product groups (the «Номенклатурная группа» reference) ─────────────────


async def read_product_groups(session: AsyncSession) -> LogisticsDictionaryRead[LogisticsProductGroupRowRead]:
    """
    Return the `dict.product_groups` options for the rates' reference column.

    The flags come from the same rows the rates' read model uses for «Опасный»
    and «ЕТСНГ». A missing table falls back to a short demo list; an existing
    empty table stays empty, as with every other dictionary here.
    """
    if not await _relation_exists(session, "product_groups"):
        return _payload(
            [
                LogisticsProductGroupRowRead(
                    id=f"fallback-product-group:{index}",
                    code=code,
                    name=name,
                    isHazardous=hazardous,
                    tariffNomenclature=tariff,
                )
                for index, (code, name, hazardous, tariff) in enumerate(FALLBACK_PRODUCT_GROUPS, start=1)
            ],
            external=False,
        )
    rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            text(
                f"SELECT id, code, name, is_hazardous, "  # noqa: S608 — whitelisted identifier
                f"btrim(tariff_nomenclature) AS tariff_nomenclature "  # char(6) is blank-padded
                f"FROM {_qualified(LOGISTICS_SOURCE_SCHEMA, 'product_groups')} "
                "WHERE deleted_at IS NULL ORDER BY name"
            )
        )
    ).all()
    return _payload(
        [
            LogisticsProductGroupRowRead(
                id=str(row.id),
                code=row.code,
                name=row.name,
                # The corporate columns are nullable: a NULL flag means
                # «не опасный», a NULL nomenclature means no code to show.
                isHazardous=bool(row.is_hazardous or False),
                tariffNomenclature=row.tariff_nomenclature or "",
            )
            for row in rows
        ],
        external=True,
    )


async def _reference_labels(
    session: AsyncSession,
    table: str,
    label_column: str,
    *,
    fullname_column: str | None = None,
) -> dict[UUID, tuple[str, str, object]]:
    """
    Resolve `{id: (label, fullname, deleted_at)}` of one optional `dict` table.

    A soft-deleted row is kept with the «УДАЛЕНО: » prefix: a rate or dictionary
    card may still point at it, and hiding the label would look like missing data.
    An absent table simply yields no labels — the card itself still loads.
    """
    if not await _relation_exists(session, table):
        return {}
    columns = f"id, {label_column}"
    if fullname_column is not None:
        columns += f", {fullname_column}"
    columns += ", deleted_at"
    rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            text(f"SELECT {columns} FROM {_qualified(LOGISTICS_SOURCE_SCHEMA, table)}")  # noqa: S608 — whitelisted identifiers
        )
    ).all()
    labels: dict[UUID, tuple[str, str, object]] = {}
    for row in rows:
        label = str(getattr(row, label_column))
        fullname = str(getattr(row, fullname_column)) if fullname_column is not None else ""
        if row.deleted_at is not None:
            label = f"УДАЛЕНО: {label}"
            if fullname:
                fullname = f"УДАЛЕНО: {fullname}"
        labels[row.id] = (label, fullname, row.deleted_at)
    return labels


async def read_regions(session: AsyncSession) -> LogisticsDictionaryRead[LogisticsRegionRowRead]:
    """RF subjects with their federal district; rows sorted district → subject."""
    if not await _relation_exists(session, "regions"):
        return _payload(
            [
                LogisticsRegionRowRead(
                    id=f"fallback-region:{code}",
                    districtId=f"fallback-district:{district_short}",
                    districtShortname=district_short,
                    districtFullname=district_full,
                    code=code,
                    shortname=shortname,
                    fullname=fullname,
                )
                for district_short, district_full, code, shortname, fullname in FALLBACK_REGIONS
            ],
            external=False,
        )
    districts = await _reference_labels(session, "districts", "shortname", fullname_column="fullname")
    rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            text(
                f"SELECT id, btrim(code) AS code, shortname, fullname, district_id "  # noqa: S608 — whitelisted identifier
                f"FROM {_qualified(LOGISTICS_SOURCE_SCHEMA, 'regions')} "
                "WHERE deleted_at IS NULL ORDER BY shortname"
            )
        )
    ).all()
    regions = []
    for row in rows:
        district = districts.get(row.district_id)
        regions.append(
            LogisticsRegionRowRead(
                id=str(row.id),
                districtId=str(row.district_id) if row.district_id is not None else "",
                districtShortname=district[0] if district is not None else "",
                districtFullname=district[1] if district is not None else "",
                code=row.code,
                shortname=row.shortname,
                fullname=row.fullname or "",
            )
        )
    # The grid merges the two district columns over CONSECUTIVE rows; sorting
    # here (not only in SQL) keeps the runs together even without a district id.
    regions.sort(key=lambda region: (region.districtShortname, region.code, region.shortname))
    return _payload(regions, external=True)


async def read_routepoints(session: AsyncSession) -> LogisticsDictionaryRead[LogisticsRoutePointRowRead]:
    """Route points with resolved type, country and region labels."""
    if not await _relation_exists(session, "routepoints"):
        return _payload(
            [
                LogisticsRoutePointRowRead(
                    id=f"fallback-routepoint:{index}",
                    name=name,
                    code=code,
                    routepointTypeName=routepoint_type,
                    countryName=country,
                    regionName=region,
                    city=city,
                    cityDistrict=city_district,
                    settlement=settlement,
                    station=station,
                    port=port,
                    address=address,
                )
                for index, (
                    name,
                    code,
                    routepoint_type,
                    country,
                    region,
                    city,
                    city_district,
                    settlement,
                    station,
                    port,
                    address,
                ) in enumerate(FALLBACK_ROUTEPOINTS, start=1)
            ],
            external=False,
        )
    types = await _reference_labels(session, "routepoint_types", "name")
    countries = await _reference_labels(session, "countries", "shortname")
    regions = await _reference_labels(session, "regions", "shortname")
    columns = set(
        (
            await session.exec(  # ty: ignore[no-matching-overload]
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = :schema AND table_name = 'routepoints'"
                ),
                params={"schema": LOGISTICS_SOURCE_SCHEMA},
            )
        )
        .scalars()
        .all()
    )
    street = "street" if "street" in columns else "NULL AS street"
    building = "building" if "building" in columns else "NULL AS building"
    rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            text(
                f"SELECT id, name, btrim(code) AS code, routepoint_type_id, "  # noqa: S608 — whitelisted identifiers
                f"country_id, region_id, city, city_district, settlement, station, port, {street}, {building}, address "
                f"FROM {_qualified(LOGISTICS_SOURCE_SCHEMA, 'routepoints')} "
                "WHERE deleted_at IS NULL ORDER BY name"
            )
        )
    ).all()
    return _payload(
        [
            LogisticsRoutePointRowRead(
                id=str(row.id),
                name=row.name,
                code=row.code or "",
                routepointTypeName=types[row.routepoint_type_id][0] if row.routepoint_type_id in types else "",
                countryId=row.country_id,
                countryName=countries[row.country_id][0] if row.country_id in countries else "",
                regionName=regions[row.region_id][0] if row.region_id in regions else "",
                city=row.city or "",
                cityDistrict=row.city_district or "",
                settlement=row.settlement or "",
                station=row.station or "",
                port=row.port or "",
                street=row.street or "",
                building=row.building or "",
                address=row.address or "",
            )
            for row in rows
        ],
        external=True,
    )
