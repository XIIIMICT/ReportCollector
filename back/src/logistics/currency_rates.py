"""
USD exchange rates of «Логистика» from the corporate dump.

`raw.planning_currency_rates` holds one rate per month and currency; joining
`dict.currencies` by `currency_id` and keeping only `str_code = 'USD'` yields
the months that may appear in the «Периоды» filter. Neither table belongs to
this application — both are read-only corporate sources. A missing source is a
503 with a readable message (unlike the dictionary tabs, there is no demo
fallback here: inventing an FX rate would silently corrupt the dollar cells).
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import text
from sqlmodel.ext.asyncio.session import AsyncSession

from .constants import LOGISTICS_RAW_SCHEMA, LOGISTICS_SOURCE_SCHEMA
from .core import LogisticsSourceUnavailableError, LogisticsValidationError
from .dictionaries import qualified_table


def _missing_source(schema: str, table: str) -> LogisticsSourceUnavailableError:
    return LogisticsSourceUnavailableError(
        "Курсы валют «Логистики» недоступны: не найдена таблица "
        f"{schema}.{table}. Загрузите корпоративный дамп или укажите "
        "LOGISTICS_RAW_SCHEMA / LOGISTICS_DICT_SCHEMA."
    )


async def read_usd_rates(session: AsyncSession, *, period: date | None = None) -> dict[date, Decimal]:
    """Return the USD rate of every month the corporate source provides."""
    raw = qualified_table(LOGISTICS_RAW_SCHEMA, "planning_currency_rates")
    currencies = qualified_table(LOGISTICS_SOURCE_SCHEMA, "currencies")
    for name in (
        f"{LOGISTICS_RAW_SCHEMA}.planning_currency_rates",
        f"{LOGISTICS_SOURCE_SCHEMA}.currencies",
    ):
        exists = await session.scalar(text("SELECT to_regclass(:name) IS NOT NULL").bindparams(name=name))
        if not exists:
            schema, table = name.split(".", 1)
            raise _missing_source(schema, table)
    month_filter = " AND p.month = :month" if period is not None else ""
    statement = text(
        f"SELECT p.month, p.rate FROM {raw} p "  # noqa: S608 — quoted identifiers
        f"JOIN {currencies} c ON c.id = p.currency_id "
        f"WHERE c.str_code = 'USD'{month_filter} ORDER BY p.month"
    )
    if period is not None:
        statement = statement.bindparams(month=period)
    rows = (
        await session.exec(  # ty: ignore[no-matching-overload]
            statement
        )
    ).all()
    return {row.month: row.rate for row in rows}


def available_periods(rates: dict[date, Decimal]) -> list[date]:
    """Months with a rate, newest first — the options of the «Периоды» filter."""
    return sorted(rates, reverse=True)


def rate_for_period(rates: dict[date, Decimal], period: date, *, allow_latest: bool = False) -> Decimal:
    """
    Return the rate of one period.

    The UI never offers a month without a rate; `allow_latest` is only for
    replaying an old undo snapshot whose period may have left the source.
    """
    rate = rates.get(period)
    if rate is not None:
        return rate
    if allow_latest and rates:
        return rates[max(rates)]
    message = f"Период {period.month:02d}.{period.year} недоступен: нет курса USD."
    raise LogisticsValidationError(message)
