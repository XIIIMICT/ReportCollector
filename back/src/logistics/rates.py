"""The «Ставки» main table: reads, cell edits and computed columns."""

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, Literal, NoReturn
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Row
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.collab.locking import lock_rows, project_write
from src.logistics.constants import LOGISTICS_PROJECT_KEY, LOGISTICS_SOURCE_SCHEMA
from src.logistics.core import (
    LogisticsNotFoundError,
    LogisticsSourceUnavailableError,
    LogisticsValidationError,
)
from src.logistics.currency_rates import available_periods, rate_for_period, read_usd_rates
from src.logistics.dictionaries import country_market, qualified_table
from src.logistics.models import (
    LogisticsDeliveryCost,
    LogisticsDeliveryRoute,
    LogisticsPriceKind,
)
from src.logistics.schemas import (
    LogisticsRateCreateRequest,
    LogisticsRatePeriodRead,
    LogisticsRateRowRead,
    LogisticsRateViewRead,
)

if TYPE_CHECKING:
    from src.auth.models import User


def _invalid(message: str) -> NoReturn:
    raise LogisticsValidationError(message)


def _missing(message: str) -> NoReturn:
    raise LogisticsNotFoundError(message)


_RUB_FIELDS: dict[str, str] = {
    "freightRateRub": "freight_rate_rub",
    "pprRateRub": "ppr_rate_rub",
    "deliveryRateRub": "delivery_rate_rub",
}
# The dollar cells are editable input fields, not read-only projections. Each
# pair is stored in both currencies; the field the client sent decides which
# one is authoritative and which one the server recomputes.
_USD_FIELDS: dict[str, str] = {
    "freightRateUsd": "freight_rate_usd",
    "pprRateUsd": "ppr_rate_usd",
    "deliveryRateUsd": "delivery_rate_usd",
}
_RATE_PAIRS: dict[str, tuple[str, str]] = {
    **{field: (attr, _USD_FIELDS[field.replace("Rub", "Usd")]) for field, attr in _RUB_FIELDS.items()},
    **{field: (attr, _RUB_FIELDS[field.replace("Usd", "Rub")]) for field, attr in _USD_FIELDS.items()},
}
_RATE_LABELS: dict[str, str] = {
    "freightRateRub": "Ставка фрахта, руб./т",
    "freightRateUsd": "Ставка фрахта, дол./т",
    "pprRateRub": "Ставка ППР, руб./т",
    "pprRateUsd": "Ставка ППР, дол./т",
    "deliveryRateRub": "Отправка из А до Б, руб./т",
    "deliveryRateUsd": "Отправка из А до Б, дол./т",
}
# Route fields are read-only from the moment the route is created: the route is
# one global record shown in every later period, so changing it in one period
# would silently change history in all of them.
RATE_EDITABLE_FIELDS: frozenset[str] = frozenset({*_RUB_FIELDS, *_USD_FIELDS, "note"})
_ROUTE_FIELD_NAMES: frozenset[str] = frozenset(
    {
        "assetId",
        "productGroupId",
        "countryFromId",
        "countryToId",
        "transportTypeId",
        "vehicleTypeId",
        "loadingTons",
        "priceKind",
        "originPointId",
        "destinationPointId",
    }
)
_EXTERNAL_KEY_FIELDS: frozenset[str] = frozenset(
    {
        "assetId",
        "productGroupId",
        "countryFromId",
        "countryToId",
        "transportTypeId",
        "vehicleTypeId",
        "originPointId",
        "destinationPointId",
    }
)

# Each map is keyed by the source UUID; the tuple carries the display fields
# and the `deleted_at` marker used by the «УДАЛЕНО: » prefix. A country also
# carries its computed market (РФ/БЗ/ДЗ) — the direction is derived from it.
OrgMap = dict[UUID, tuple[str, object]]
CountryMap = dict[UUID, tuple[str, str, object]]
TypeMap = dict[UUID, tuple[str, object]]
VehicleMap = dict[UUID, tuple[str, object]]
# label «name (code)», hazardous flag, tariff nomenclature, `deleted_at` marker.
ProductGroupMap = dict[UUID, tuple[str, bool, str, object]]
# label «name (code)» (or just the name when the code is empty), `deleted_at`.
RoutePointMap = dict[UUID, tuple[str, object]]
MappingMap = dict[UUID, set[UUID]]


def rate_direction(from_market: str | None, to_market: str | None) -> Literal["РФ", "БЗ", "ДЗ", "Импорт", "Экспорт"]:
    """
    Return the computed «Направление».

    A shipment from Russia is classified by the DESTINATION market — «РФ»,
    «БЗ» or «ДЗ» (Russia → Belarus is «БЗ», Russia → Germany is «ДЗ»). Any
    other departure is an import when it arrives in Russia and an export
    otherwise.
    """
    if from_market == "РФ":
        return to_market if to_market in {"РФ", "БЗ", "ДЗ"} else "ДЗ"  # type: ignore[return-value]
    return "Импорт" if to_market == "РФ" else "Экспорт"


def _deleted_label(label: str, deleted_at: object) -> str:
    return f"УДАЛЕНО: {label}" if deleted_at is not None else label


def _usd_dec(value: Decimal, rate: Decimal) -> Decimal:
    """Convert a rub amount to dollars: RUB / rate, two places, half up."""
    return (value / rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _rub_dec(value: Decimal, rate: Decimal) -> Decimal:
    """Convert a dollar amount to rubles: USD * rate, two places, half up."""
    return (value * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _net_rub(freight: Decimal, ppr: Decimal, delivery: Decimal) -> Decimal:
    """«Ставка за 1 тонну» in rubles: the sum of the three editable rates."""
    return (freight + ppr + delivery).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _net_usd(freight_usd: Decimal, ppr_usd: Decimal, delivery_usd: Decimal) -> float:
    """Sum the three stored dollar cells into the net dollar rate."""
    return float((freight_usd + ppr_usd + delivery_usd).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _prev_period(period: date) -> date:
    """Return the first day of the previous month (December wraps a year)."""
    return date(period.year - 1, 12, 1) if period.month == 1 else date(period.year, period.month - 1, 1)


def _cost_nets(cost: LogisticsDeliveryCost | None) -> tuple[float | None, float | None]:
    """Net rates of a cost row; an empty (or missing) row has no net at all."""
    if cost is None or all(
        getattr(cost, attr) is None for attr in ("freight_rate_rub", "ppr_rate_rub", "delivery_rate_rub")
    ):
        return None, None
    rub = _net_rub(
        cost.freight_rate_rub or Decimal(0),
        cost.ppr_rate_rub or Decimal(0),
        cost.delivery_rate_rub or Decimal(0),
    )
    if all(getattr(cost, attr) is None for attr in ("freight_rate_usd", "ppr_rate_usd", "delivery_rate_usd")):
        return float(rub), None
    usd = _net_usd(
        cost.freight_rate_usd or Decimal(0),
        cost.ppr_rate_usd or Decimal(0),
        cost.delivery_rate_usd or Decimal(0),
    )
    return float(rub), usd


def _rate_key(row: LogisticsDeliveryRoute) -> tuple[UUID, UUID, UUID, UUID, UUID | None]:
    """Natural identity of a route: asset × route × transport × vehicle."""
    return (
        row.org_id,
        row.country_from_id,
        row.country_to_id,
        row.transport_type_id,
        row.vehicle_type_id,
    )


async def _prev_month_nets(
    session: AsyncSession,
    *,
    period: date,
    org_ids: set[UUID],
) -> dict[UUID, tuple[float | None, float | None]]:
    """Previous month's net rates keyed by ROUTE id (only routes that existed then)."""
    prev = _prev_period(period)
    rows = (
        await session.exec(
            select(LogisticsDeliveryCost)
            .join(
                LogisticsDeliveryRoute,
                col(LogisticsDeliveryCost.route_id) == col(LogisticsDeliveryRoute.id),
            )
            .where(col(LogisticsDeliveryCost.period_date) == prev)
            .where(col(LogisticsDeliveryRoute.period_date) <= prev)
            .where(col(LogisticsDeliveryRoute.org_id).in_(org_ids))
            .order_by(col(LogisticsDeliveryCost.created_at), col(LogisticsDeliveryCost.id))
        )
    ).all()
    return {row.route_id: _cost_nets(row) for row in rows}


def _decimal(value: object, *, field: str) -> Decimal:
    """Non-negative decimal with at most two places; stored quantized."""
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError) as error:
        message = f"Некорректное число в поле «{field}»."
        raise LogisticsValidationError(message) from error
    if parsed < 0:
        message = f"Поле «{field}» не может быть отрицательным."
        raise LogisticsValidationError(message)
    quantized = parsed.quantize(Decimal("0.01"))
    if quantized != parsed:
        message = f"Поле «{field}» должно иметь не более двух знаков после запятой."
        raise LogisticsValidationError(message)
    return quantized


async def _require_external_tables(session: AsyncSession, schema: str) -> None:
    """
    Fail with a readable message when the corporate dictionaries are absent.

    The route table references them by FOREIGN KEY (migration 0055), so unlike
    the read-only dictionaries there is no fallback here. The check is one
    cheap `to_regclass` query.
    """
    tables = (
        "orgs",
        "countries",
        "transport_types",
        "vehicle_types",
        "transport_types_vehicle_types",
        "product_groups",
        "routepoints",
    )
    checks = " OR ".join(f"to_regclass(:t{index}) IS NULL" for index in range(len(tables)))
    statement = text(f"SELECT {checks}").bindparams(
        **{f"t{index}": f"{schema}.{table}" for index, table in enumerate(tables)}
    )
    missing = (await session.exec(statement)).scalars().one()  # ty: ignore[no-matching-overload]
    if missing:
        message = (
            "Справочники «Логистики» недоступны: в схеме "
            f"{schema} нет нужных таблиц. Загрузите справочники dict "
            "или укажите LOGISTICS_DICT_SCHEMA."
        )
        raise LogisticsSourceUnavailableError(message)


async def _external_maps(
    session: AsyncSession,
    *,
    refs: LogisticsDeliveryRoute | LogisticsRateCreateRequest | None = None,
) -> tuple[OrgMap, CountryMap, TypeMap, VehicleMap, MappingMap, ProductGroupMap, RoutePointMap]:
    """Resolve labels for a page or just the references belonging to one route."""
    schema = LOGISTICS_SOURCE_SCHEMA
    await _require_external_tables(session, schema)

    async def lookup(table: str, projection: str, *ids: UUID | None) -> Sequence[Row[Any]]:
        statement = f"SELECT {projection} FROM {qualified_table(schema, table)}"  # noqa: S608
        if refs is not None:
            statement += " WHERE id = ANY(CAST(:ids AS uuid[]))"
        result = await session.exec(  # ty: ignore[no-matching-overload]
            text(statement), params={"ids": [item for item in ids if item is not None]} if refs is not None else None
        )
        return result.all()

    if isinstance(refs, LogisticsDeliveryRoute):
        org, origin_country, destination_country = refs.org_id, refs.country_from_id, refs.country_to_id
        transport, vehicle, group = refs.transport_type_id, refs.vehicle_type_id, refs.product_group_id
        origin, destination = refs.origin_point_id, refs.destination_point_id
    elif refs is not None:
        org, origin_country, destination_country = refs.assetId, refs.countryFromId, refs.countryToId
        transport, vehicle, group = refs.transportTypeId, refs.vehicleTypeId, refs.productGroupId
        origin, destination = refs.originPointId, refs.destinationPointId
    else:
        org = origin_country = destination_country = transport = vehicle = group = origin = destination = None

    org_rows = await lookup("orgs", "id, prefix_ru, deleted_at", org)
    country_rows = await lookup(
        "countries", "id, shortname, alpha2, ts, sng, deleted_at", origin_country, destination_country
    )
    type_rows = await lookup("transport_types", "id, shortname, deleted_at", transport)
    vehicle_rows = await lookup("vehicle_types", "id, name, deleted_at", vehicle)
    transport_filter = " AND m.transport_type_id = :transport" if refs is not None else ""
    mapping_rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            text(
                "SELECT m.transport_type_id, m.vehicle_type_id "  # noqa: S608
                f"FROM {qualified_table(schema, 'transport_types_vehicle_types')} m "
                f"JOIN {qualified_table(schema, 'vehicle_types')} v "
                "ON v.id = m.vehicle_type_id AND v.deleted_at IS NULL "
                f"WHERE m.deleted_at IS NULL{transport_filter}"
            ),
            params={"transport": transport} if refs is not None else None,
        )
    ).all()
    group_rows = await lookup(
        "product_groups",
        "id, name, code, is_hazardous, btrim(tariff_nomenclature) AS tariff_nomenclature, deleted_at",
        group,
    )
    routepoint_rows = await lookup("routepoints", "id, name, btrim(code) AS code, deleted_at", origin, destination)
    mappings: MappingMap = {}
    for transport_id, vehicle_id in mapping_rows:
        mappings.setdefault(transport_id, set()).add(vehicle_id)
    return (
        {row.id: (row.prefix_ru, row.deleted_at) for row in org_rows},
        {row.id: (row.shortname, country_market(row.alpha2, row.ts, row.sng), row.deleted_at) for row in country_rows},
        {row.id: (row.shortname, row.deleted_at) for row in type_rows},
        {row.id: (row.name, row.deleted_at) for row in vehicle_rows},
        mappings,
        {
            row.id: (
                f"{row.name} ({row.code})",
                bool(row.is_hazardous or False),
                row.tariff_nomenclature or "",
                row.deleted_at,
            )
            for row in group_rows
        },
        {
            row.id: (
                f"{row.name} ({row.code})" if row.code else row.name,
                row.deleted_at,
            )
            for row in routepoint_rows
        },
    )


def _cost_float(cost: LogisticsDeliveryCost | None, attr: str) -> float | None:
    if cost is None:
        return None
    value = getattr(cost, attr)
    return float(value) if value is not None else None


def _rate_row_read(
    route: LogisticsDeliveryRoute,
    period: date,
    cost: LogisticsDeliveryCost | None,
    orgs: OrgMap,
    countries: CountryMap,
    transports: TypeMap,
    vehicles: VehicleMap,
    groups: ProductGroupMap,
    routepoints: RoutePointMap,
    prev_net: tuple[float | None, float | None] | None = None,
) -> LogisticsRateRowRead:
    org = orgs.get(route.org_id)
    country_from = countries.get(route.country_from_id)
    country_to = countries.get(route.country_to_id)
    transport = transports.get(route.transport_type_id)
    vehicle = vehicles.get(route.vehicle_type_id) if route.vehicle_type_id is not None else None
    group = groups.get(route.product_group_id) if route.product_group_id is not None else None
    origin = routepoints.get(route.origin_point_id) if route.origin_point_id is not None else None
    destination = routepoints.get(route.destination_point_id) if route.destination_point_id is not None else None
    net_rub, net_usd = _cost_nets(cost)
    prev_rub: float | None = None
    prev_usd: float | None = None
    deviation: float | None = None
    deviation_usd: float | None = None
    if prev_net is not None:
        prev_rub, prev_usd = prev_net
        if prev_rub is not None and net_rub is not None:
            deviation = round(net_rub - prev_rub, 2)
        if prev_usd is not None and net_usd is not None:
            deviation_usd = round(net_usd - prev_usd, 2)
    # «%» is temporarily the same rub difference; the real percentage
    # formula arrives with the customer's source.
    return LogisticsRateRowRead(
        id=route.id,
        periodDate=period,
        assetId=route.org_id,
        assetName=_deleted_label(*org) if org is not None else "",
        productGroupId=route.product_group_id,
        productGroupName=_deleted_label(group[0], group[3]) if group is not None else "",
        dangerous=group[1] if group is not None else False,
        etsng=group[2] if group is not None else "",
        direction=rate_direction(
            country_from[1] if country_from is not None else None,
            country_to[1] if country_to is not None else None,
        ),
        countryFromId=route.country_from_id,
        countryFromName=_deleted_label(country_from[0], country_from[2]) if country_from is not None else "",
        originPointId=route.origin_point_id,
        originPoint=_deleted_label(*origin) if origin is not None else None,
        countryToId=route.country_to_id,
        countryToName=_deleted_label(country_to[0], country_to[2]) if country_to is not None else "",
        destinationPointId=route.destination_point_id,
        destinationPoint=_deleted_label(*destination) if destination is not None else None,
        transportTypeId=route.transport_type_id,
        transportTypeName=_deleted_label(*transport) if transport is not None else "",
        vehicleTypeId=route.vehicle_type_id,
        vehicleTypeName=_deleted_label(*vehicle) if vehicle is not None else "",
        loadingTons=float(route.loading_tons),
        freightRateRub=_cost_float(cost, "freight_rate_rub"),
        freightRateUsd=_cost_float(cost, "freight_rate_usd"),
        pprRateRub=_cost_float(cost, "ppr_rate_rub"),
        pprRateUsd=_cost_float(cost, "ppr_rate_usd"),
        deliveryRateRub=_cost_float(cost, "delivery_rate_rub"),
        deliveryRateUsd=_cost_float(cost, "delivery_rate_usd"),
        netRateRub=net_rub,
        netRateUsd=net_usd,
        prevNetRateRub=prev_rub,
        prevNetRateUsd=prev_usd,
        deviationRub=deviation,
        deviationUsd=deviation_usd,
        deviationPercent=deviation,
        priceKind=route.price_kind,
        note=cost.note if cost is not None else None,
        createdAt=route.created_at,
        updatedAt=cost.updated_at if cost is not None else route.updated_at,
        updatedBy=(cost.updated_by if cost is not None else route.updated_by),
    )


async def _costs_for(session: AsyncSession, period: date, route_ids: list[UUID]) -> dict[UUID, LogisticsDeliveryCost]:
    if not route_ids:
        return {}
    rows = (
        await session.exec(
            select(LogisticsDeliveryCost)
            .where(col(LogisticsDeliveryCost.period_date) == period)
            .where(col(LogisticsDeliveryCost.route_id).in_(route_ids))
        )
    ).all()
    return {row.route_id: row for row in rows}


async def read_rate_rows(
    session: AsyncSession,
    *,
    period_date: date,
    row_ids: list[UUID] | None = None,
    asset_ids: set[UUID] | None = None,
) -> list[LogisticsRateRowRead]:
    """
    Return the rows visible in a period.

    All routes started on or before it are shown; a missing cost row for this
    period renders as empty right-hand cells.
    """
    query = (
        select(LogisticsDeliveryRoute)
        .where(col(LogisticsDeliveryRoute.period_date) <= period_date)
        .order_by(col(LogisticsDeliveryRoute.created_at), col(LogisticsDeliveryRoute.id))
    )
    if row_ids is not None:
        query = query.where(col(LogisticsDeliveryRoute.id).in_(row_ids))
    if asset_ids is not None:
        query = query.where(col(LogisticsDeliveryRoute.org_id).in_(asset_ids))
    routes = (await session.exec(query)).all()
    costs = await _costs_for(session, period_date, [row.id for row in routes])
    orgs, countries, transports, vehicles, _mappings, groups, routepoints = await _external_maps(session)
    scope = asset_ids if asset_ids is not None else {row.org_id for row in routes}
    prev = await _prev_month_nets(session, period=period_date, org_ids=scope)
    return [
        _rate_row_read(
            row,
            period_date,
            costs.get(row.id),
            orgs,
            countries,
            transports,
            vehicles,
            groups,
            routepoints,
            prev.get(row.id),
        )
        for row in routes
    ]


async def read_rate_row(session: AsyncSession, route_id: UUID, period: date) -> LogisticsRateRowRead:
    route = await session.get(LogisticsDeliveryRoute, route_id)
    if route is None:
        _missing("Строка ставки не найдена.")
    costs = await _costs_for(session, period, [route_id])
    orgs, countries, transports, vehicles, _mappings, groups, routepoints = await _external_maps(session, refs=route)
    prev = await _prev_month_nets(session, period=period, org_ids={route.org_id})
    return _rate_row_read(
        route,
        period,
        costs.get(route_id),
        orgs,
        countries,
        transports,
        vehicles,
        groups,
        routepoints,
        prev.get(route_id),
    )


async def read_rate_view(
    session: AsyncSession, *, month: int, year: int, asset_ids: set[UUID] | None = None
) -> LogisticsRateViewRead:
    if not 1 <= month <= 12:
        _invalid("Месяц должен быть от 1 до 12.")
    period = date(year, month, 1)
    rates = await read_usd_rates(session, period=period)
    usd_rate = rate_for_period(rates, period)
    return LogisticsRateViewRead(
        periodDate=period,
        usdRate=float(usd_rate),
        rows=await read_rate_rows(session, period_date=period, asset_ids=asset_ids),
    )


async def read_rate_periods(session: AsyncSession) -> list[LogisticsRatePeriodRead]:
    """List the months with a USD rate, newest first, for the «Периоды» filter."""
    return [
        LogisticsRatePeriodRead(year=period.year, month=period.month)
        for period in available_periods(await read_usd_rates(session))
    ]


async def read_rate_snapshot(session: AsyncSession, route: LogisticsDeliveryRoute) -> dict[str, object]:
    costs = (
        await session.exec(select(LogisticsDeliveryCost).where(col(LogisticsDeliveryCost.route_id) == route.id))
    ).all()
    return {**rate_snapshot(route), "costs": [cost.model_dump(mode="json") for cost in costs]}


def rate_snapshot(route: LogisticsDeliveryRoute, cost: LogisticsDeliveryCost | None = None) -> dict[str, object]:
    """Return the replayable snapshot of a created route (no cost at insert)."""
    snapshot: dict[str, object] = {
        "id": str(route.id),
        # The creation timestamp keeps a restored (undone delete) route in its
        # place: the period view is ordered by it.
        "createdAt": route.created_at.isoformat(),
        "periodDate": route.period_date.isoformat(),
        "assetId": str(route.org_id),
        "productGroupId": str(route.product_group_id) if route.product_group_id is not None else None,
        "countryFromId": str(route.country_from_id),
        "originPointId": str(route.origin_point_id) if route.origin_point_id is not None else None,
        "countryToId": str(route.country_to_id),
        "destinationPointId": str(route.destination_point_id) if route.destination_point_id is not None else None,
        "transportTypeId": str(route.transport_type_id),
        "vehicleTypeId": str(route.vehicle_type_id) if route.vehicle_type_id is not None else None,
        "loadingTons": float(route.loading_tons),
        "priceKind": route.price_kind.value,
    }
    if cost is not None:
        snapshot.update(
            {
                "freightRateRub": _cost_float(cost, "freight_rate_rub"),
                "freightRateUsd": _cost_float(cost, "freight_rate_usd"),
                "pprRateRub": _cost_float(cost, "ppr_rate_rub"),
                "pprRateUsd": _cost_float(cost, "ppr_rate_usd"),
                "deliveryRateRub": _cost_float(cost, "delivery_rate_rub"),
                "deliveryRateUsd": _cost_float(cost, "delivery_rate_usd"),
                "note": cost.note,
            }
        )
    return snapshot


async def _active_reference(
    row_id: object,
    labels: Mapping[UUID, tuple[object, ...]],
    *,
    field: str,
) -> UUID:
    try:
        parsed = UUID(str(row_id))
    except ValueError as error:
        message = f"Некорректное значение в поле «{field}»."
        raise LogisticsValidationError(message) from error
    entry = labels.get(parsed)
    if entry is None:
        message = f"Значение поля «{field}» отсутствует в справочнике."
        raise LogisticsValidationError(message)
    if entry[-1] is not None:
        message = f"Значение поля «{field}» помечено на удаление и не может быть выбрано."
        raise LogisticsValidationError(message)
    return parsed


def _validate_routepoints(origin_id: UUID | None, destination_id: UUID | None) -> None:
    """Reject a route that starts and ends at the same point."""
    if origin_id is not None and origin_id == destination_id:
        _invalid("Пункт отправления и пункт назначения должны различаться.")


async def _validate_vehicle(
    *,
    transport_type_id: UUID,
    vehicle_type_id: UUID | None,
    mappings: MappingMap,
    vehicles: VehicleMap,
) -> UUID | None:
    allowed = mappings.get(transport_type_id, set())
    if vehicle_type_id is None:
        if allowed:
            message = "Для выбранного типа транспортного средства нужно выбрать тип подвижного состава."
            raise LogisticsValidationError(message)
        return None
    entry = vehicles.get(vehicle_type_id)
    if entry is None or entry[-1] is not None:
        message = "Выбранный тип подвижного состава отсутствует в справочнике."
        raise LogisticsValidationError(message)
    if vehicle_type_id not in allowed:
        message = "Тип подвижного состава не соответствует выбранному типу транспортного средства."
        raise LogisticsValidationError(message)
    return vehicle_type_id


@project_write(LOGISTICS_PROJECT_KEY, exclusive=False)
async def create_rate(
    session: AsyncSession,
    *,
    request: LogisticsRateCreateRequest,
    editor: User,
) -> tuple[LogisticsDeliveryRoute, LogisticsRateRowRead]:
    """Insert ONE route row; the cost half stays empty until a cost is typed."""
    if request.periodDate.day != 1:
        _invalid("Период ставки должен быть первым числом месяца.")
    if request.assetId is None:
        _invalid("Выберите актив.")
    orgs, countries, transports, vehicles, mappings, groups, routepoints = await _external_maps(session, refs=request)
    # The period must have an FX rate even though no cost is written yet: the
    # grid cannot show a conversion in a month the toolbar would refuse.
    rate_for_period(await read_usd_rates(session, period=request.periodDate), request.periodDate)
    org_id = await _active_reference(request.assetId, orgs, field="Актив")
    product_group_id = (
        await _active_reference(request.productGroupId, groups, field="Номенклатурная группа")
        if request.productGroupId is not None
        else None
    )
    country_from_id = await _active_reference(request.countryFromId, countries, field="Страна отправления")
    country_to_id = await _active_reference(request.countryToId, countries, field="Страна назначения")
    origin_point_id = (
        await _active_reference(request.originPointId, routepoints, field="Пункт отправления (А)")
        if request.originPointId is not None
        else None
    )
    destination_point_id = (
        await _active_reference(request.destinationPointId, routepoints, field="Пункт назначения (Б)")
        if request.destinationPointId is not None
        else None
    )
    _validate_routepoints(origin_point_id, destination_point_id)
    transport_type_id = await _active_reference(request.transportTypeId, transports, field="Тип транспорта")
    vehicle_type_id = await _validate_vehicle(
        transport_type_id=transport_type_id,
        vehicle_type_id=request.vehicleTypeId,
        mappings=mappings,
        vehicles=vehicles,
    )
    route = LogisticsDeliveryRoute(
        id=uuid4(),
        period_date=request.periodDate,
        org_id=org_id,
        product_group_id=product_group_id,
        country_from_id=country_from_id,
        country_to_id=country_to_id,
        transport_type_id=transport_type_id,
        vehicle_type_id=vehicle_type_id,
        loading_tons=request.loadingTons,
        price_kind=request.priceKind,
        origin_point_id=origin_point_id,
        destination_point_id=destination_point_id,
        updater_user_id=editor.id,
    )
    session.add(route)
    await session.flush()
    values = request.model_dump()
    for pair in (
        ("freightRateRub", "freightRateUsd"),
        ("pprRateRub", "pprRateUsd"),
        ("deliveryRateRub", "deliveryRateUsd"),
    ):
        field = next((name for name in pair if values[name] is not None), None)
        if field is not None:
            await _update_rate_cell(
                session, route_id=route.id, field=field, value=values[field], period=request.periodDate, editor=editor
            )
    if request.note:
        await _update_rate_cell(
            session, route_id=route.id, field="note", value=request.note, period=request.periodDate, editor=editor
        )
    cost = (await _costs_for(session, request.periodDate, [route.id])).get(route.id)
    return route, _rate_row_read(
        route, request.periodDate, cost, orgs, countries, transports, vehicles, groups, routepoints
    )


@project_write(LOGISTICS_PROJECT_KEY, exclusive=False)
async def delete_rate(session: AsyncSession, *, route_id: UUID) -> tuple[date, dict[str, object]]:
    """Delete a route and snapshot its period costs for undo."""
    await lock_rows(session, [f"l_delivery_routes/{route_id}"])
    route = await session.get(LogisticsDeliveryRoute, route_id)
    if route is None:
        _missing("Строка ставки не найдена.")
    period = route.period_date
    costs = (
        await session.exec(select(LogisticsDeliveryCost).where(col(LogisticsDeliveryCost.route_id) == route_id))
    ).all()
    snapshot = {**rate_snapshot(route), "costs": [cost.model_dump(mode="json") for cost in costs]}
    for cost in costs:
        await session.delete(cost)
    await session.flush()
    await session.delete(route)
    await session.flush()
    return period, snapshot


async def read_route_period(session: AsyncSession, route_id: UUID) -> date:
    """Start period of a route — the default edit period for legacy callers."""
    route = await session.get(LogisticsDeliveryRoute, route_id)
    if route is None:
        _missing("Строка ставки не найдена.")
    return route.period_date


async def _cost_row(session: AsyncSession, *, route_id: UUID, period: date, editor: User) -> LogisticsDeliveryCost:
    costs = await _costs_for(session, period, [route_id])
    cost = costs.get(route_id)
    if cost is None:
        cost = LogisticsDeliveryCost(
            id=uuid4(),
            route_id=route_id,
            period_date=period,
            updater_user_id=editor.id,
        )
        session.add(cost)
        await session.flush()
    return cost


def _drop_empty_cost(cost: LogisticsDeliveryCost) -> bool:
    """Return whether no cost field is filled — then the row must not survive."""
    return all(
        getattr(cost, attr) is None
        for attr in (
            "freight_rate_rub",
            "freight_rate_usd",
            "ppr_rate_rub",
            "ppr_rate_usd",
            "delivery_rate_rub",
            "delivery_rate_usd",
            "note",
        )
    )


async def _update_rate_cell(
    session: AsyncSession,
    *,
    route_id: UUID,
    field: str,
    value: object,
    period: date | None,
    editor: User,
    allowed_asset_ids: set[UUID] | None = None,
) -> tuple[object, object]:
    """Apply one cost cell for the viewed period; return journal old/new values."""
    if field not in RATE_EDITABLE_FIELDS:
        _invalid(f"Поле «{field}» недоступно для редактирования.")
    await lock_rows(session, [f"l_delivery_routes/{route_id}"])
    route = await session.get(LogisticsDeliveryRoute, route_id, populate_existing=True)
    if route is None or (allowed_asset_ids is not None and route.org_id not in allowed_asset_ids):
        # A worker does not learn that another asset's route exists.
        _missing("Строка ставки не найдена.")
    period = route.period_date if period is None else period
    if period.day != 1:
        _invalid("Период ставки должен быть первым числом месяца.")
    if period < route.period_date:
        _invalid("Нельзя вносить стоимость в период раньше добавления маршрута.")
    cost = await _cost_row(session, route_id=route_id, period=period, editor=editor)
    old: object
    new: object
    if field in _RATE_PAIRS:
        entered_attr, derived_attr = _RATE_PAIRS[field]
        old = getattr(cost, entered_attr)
        entered = None if value in (None, "") else _decimal(value, field=_RATE_LABELS[field])
        # Only the typed currency is trusted; the counterpart is recomputed with
        # the USD rate of THIS period, not of the route's creation period.
        period_rate = rate_for_period(await read_usd_rates(session, period=period), period)
        if entered is None:
            derived = None
        elif entered_attr.endswith("_rub"):
            derived = _usd_dec(entered, period_rate)
        else:
            derived = _rub_dec(entered, period_rate)
        setattr(cost, entered_attr, entered)
        setattr(cost, derived_attr, derived)
        cost.net_rate_rub = (
            _net_rub(
                cost.freight_rate_rub or Decimal(0),
                cost.ppr_rate_rub or Decimal(0),
                cost.delivery_rate_rub or Decimal(0),
            )
            if any(
                getattr(cost, attr) is not None for attr in ("freight_rate_rub", "ppr_rate_rub", "delivery_rate_rub")
            )
            else None
        )
        new = entered
    else:
        old = cost.note
        cost.note = str(value).strip() if value not in (None, "") else None
        new = cost.note
    old = float(old) if isinstance(old, Decimal) else old
    new = float(new) if isinstance(new, Decimal) else new
    if _drop_empty_cost(cost):
        await session.delete(cost)
    else:
        cost.updated_at = datetime.now(UTC)
        cost.updater_user_id = editor.id
        session.add(cost)
    await session.flush()
    return old, new


@project_write(LOGISTICS_PROJECT_KEY, exclusive=False)
async def update_rate_cell(
    session: AsyncSession,
    *,
    route_id: UUID,
    field: str,
    value: object,
    period: date | None,
    editor: User,
    allowed_asset_ids: set[UUID] | None = None,
) -> tuple[object, object]:
    return await _update_rate_cell(
        session,
        route_id=route_id,
        field=field,
        value=value,
        period=period,
        editor=editor,
        allowed_asset_ids=allowed_asset_ids,
    )


async def apply_logistics_rate_value(
    session: AsyncSession,
    *,
    row_id: UUID,
    field: str,
    value: object,
    editor: User,
    period: date | None = None,  # noqa: ARG001 — legacy journal signature
) -> None:
    """Replay creation or deletion of an immutable rate."""
    if field == "__created":
        if value is None:
            if await session.get(LogisticsDeliveryRoute, row_id) is not None:
                await delete_rate(session, route_id=row_id)
            return
        if not isinstance(value, dict):
            _invalid("Некорректное действие над строкой ставки.")
        if await session.get(LogisticsDeliveryRoute, row_id) is not None:
            return
        created_at = value.get("createdAt")
        session.add(
            LogisticsDeliveryRoute(
                id=row_id,
                **({"created_at": datetime.fromisoformat(str(created_at))} if isinstance(created_at, str) else {}),
                period_date=date.fromisoformat(str(value["periodDate"])),
                org_id=UUID(str(value["assetId"])),
                product_group_id=(UUID(str(value["productGroupId"])) if value.get("productGroupId") else None),
                country_from_id=UUID(str(value["countryFromId"])),
                country_to_id=UUID(str(value["countryToId"])),
                transport_type_id=UUID(str(value["transportTypeId"])),
                vehicle_type_id=(UUID(str(value["vehicleTypeId"])) if value.get("vehicleTypeId") is not None else None),
                loading_tons=Decimal(str(value["loadingTons"])),
                price_kind=LogisticsPriceKind(str(value["priceKind"])),
                origin_point_id=(UUID(str(value["originPointId"])) if value.get("originPointId") else None),
                destination_point_id=(
                    UUID(str(value["destinationPointId"])) if value.get("destinationPointId") else None
                ),
                updater_user_id=editor.id,
            )
        )
        await session.flush()
        session.add_all(LogisticsDeliveryCost.model_validate(cost) for cost in value.get("costs", []))
        await session.flush()
        return
    _invalid("Сохранённые ставки доступны только для просмотра.")
