import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Row
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

_IDENTIFIER = re.compile(r"[a-z_][a-z0-9_]{0,62}")
_DDL = Path(__file__).with_name("schema.sql")


def quote_schema(schema: str) -> str:
    if _IDENTIFIER.fullmatch(schema) is None:
        message = f"Invalid PostgreSQL schema name: {schema!r}"
        raise ValueError(message)
    return f'"{schema}"'


async def create_external_dict(conn: AsyncConnection, schema: str) -> None:
    """Create the corporate fixture in a dedicated empty development or test schema."""
    namespace = quote_schema(schema)
    await conn.exec_driver_sql(f"CREATE SCHEMA IF NOT EXISTS {namespace}")
    raw = await conn.get_raw_connection()
    # asyncpg executes the whole script in the SQLAlchemy transaction, including
    # COMMENT strings with semicolons.
    driver = raw.driver_connection
    if driver is None:
        message = "External dictionary bootstrap requires an asyncpg connection"
        raise RuntimeError(message)
    await driver.execute(_DDL.read_text(encoding="utf-8").replace("dict.", f"{namespace}."))


async def read_organizations(session: AsyncSession, schema: str) -> Sequence[Row[Any]]:
    namespace = quote_schema(schema)
    legacy = await session.scalar(
        text(
            "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = :schema AND table_name = 'orgs' AND column_name = 'branch')"
        ),
        {"schema": schema},
    )
    branch = "o.branch" if legacy else "b.name"
    join = "" if legacy else f"LEFT JOIN {namespace}.org_branches b ON b.id = o.org_branch_id AND b.deleted_at IS NULL"
    return (
        await session.execute(
            text(
                f"SELECT o.id, {branch} AS branch, o.shortname, o.fullname, o.inn, o.prefix_ru, o.prefix_en, "  # noqa: S608
                f"o.entry_date, o.exit_date, o.created_at, o.updated_at FROM {namespace}.orgs o {join} "
                "WHERE o.deleted_at IS NULL ORDER BY o.prefix_ru"
            )
        )
    ).all()
