"""
Read-only presence check used by `just seed-docker-current`.

Prints table presence and row counts for the marker tables written by the seed
recipes, so an operator can confirm a disposable stand was actually seeded.
It never writes, and it never prints credentials.
"""

# ruff: noqa: S608 — interpolated identifiers are fixed constants or a regex-validated schema name.

import asyncio
import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from src.config import get_settings
from src.database import async_engine

_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")
_APP_MARKERS = ("projects", "app_users", "rm_assets", "r_plans", "kppk_products", "l_hazard_classes")
_DICT_MARKERS = ("countries", "orgs", "transport_types", "vehicle_types", "transport_types_vehicle_types")


def _safe_schema(value: str, default: str) -> str:
    schema = value or default
    if not _IDENTIFIER.fullmatch(schema):
        msg = "schema name is not a plain lowercase identifier"
        raise ValueError(msg)
    return schema


async def _show(connection: AsyncConnection, schema: str, tables: tuple[str, ...]) -> None:
    for table in tables:
        qualified = f'"{schema}"."{table}"'
        exists = (
            await connection.execute(text("SELECT to_regclass(:name) IS NOT NULL"), {"name": qualified})
        ).scalar_one()
        if not exists:
            print(f"  {table}: absent")
            continue
        count = (await connection.execute(text(f"SELECT count(*) FROM {qualified}"))).scalar_one()
        print(f"  {table}: {count}")


async def _run() -> None:
    settings = get_settings()
    app_schema = _safe_schema(settings.postgres_schema or "", "rc")
    dict_schema = _safe_schema(settings.logistics_dict_schema, "dict")
    print("=== SEED PRESENCE (read-only) ===")
    print(f"app schema : {app_schema}")
    async with async_engine.connect() as connection:
        await _show(connection, app_schema, _APP_MARKERS)
    print(f"dict schema: {dict_schema}")
    async with async_engine.connect() as connection:
        await _show(connection, dict_schema, _DICT_MARKERS)


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
