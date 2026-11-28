"""
Deterministic, disposable-only ~94k-row renovation plan fixture for browser profiling.

This is deliberately NOT part of `just seed`, `just seed-renovation` or app
startup. It creates and owns one dedicated `rc_perf*` schema on a loopback
database, refuses any other target, and marks that schema so `remove` drops
nothing it did not create.

    set RC_LARGE_PLAN_FIXTURE=1
    set RC_LARGE_PLAN_PASSWORD=<synthetic test password>
    set POSTGRES_PASSWORD=<disposable database password>
    uv run --directory back -m src.scripts.seed_large_plan_fixture apply \
        --schema rc_perf_b1 --target-rows 94000
    uv run --directory back -m src.scripts.seed_large_plan_fixture verify \
        --schema rc_perf_b1 --min-rows 90000
    uv run --directory back -m src.scripts.seed_large_plan_fixture remove \
        --schema rc_perf_b1

The seeded rows are synthetic: no workbook, corporate export or personal data
is read. `verify` is the discovery gate for the browser harness — a tiny seed
must fail it rather than silently produce "large plan" measurements.
"""

import argparse
import asyncio
import json
import os
import re
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, NoReturn
from urllib.parse import quote_plus
from uuid import UUID, uuid4

from sqlalchemy import insert, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlmodel import SQLModel, col, select

# SQL identifiers cannot be bound; every interpolated schema name passes
# SCHEMA_PATTERN before it reaches one of these statements.
# ruff: noqa: S608

FIXTURE_ENV = "RC_LARGE_PLAN_FIXTURE"
PASSWORD_ENV = "RC_LARGE_PLAN_PASSWORD"  # noqa: S105  # environment variable NAME
MANIFEST_TABLE = "rc_large_plan_fixture"
SCHEMA_PATTERN = re.compile(r"rc_perf[a-z0-9_]*")
MANIFEST_ID = "large-plan-browser-fixture"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "::ffff:127.0.0.1"})
# The persistent developer schema is `rc`; the only pre-existing disposable
# database used by the isolated CI stack is `rc_ci`.
ALLOWED_DATABASES = frozenset({"rc_ci"})
SYNTHETIC_AUTH_SECRET = "large-plan-fixture-only-secret-at-least-32-chars"  # noqa: S105  # synthetic default
SYNTHETIC_ADMIN_EMAIL = "fixture-admin@example.ru"

# Three of the 217 form fields are plain booleans; three are nullable.
BOOLEAN_FIELDS = (
    "has_materials_in_work_or_repair",
    "materials_are_critical",
    "contractor_supplied_materials_are_critical",
)


def _fail(message: str) -> NoReturn:
    """Guard failures are CLI errors, not exceptions with tracebacks."""
    raise SystemExit(message)


def fixture_enabled() -> bool:
    """Explicit opt-in; no default path can reach this fixture."""
    return os.environ.get(FIXTURE_ENV) == "1"


def fixture_password() -> str:
    password = os.environ.get(PASSWORD_ENV, "")
    if len(password) < 8:
        msg = f"Set {PASSWORD_ENV} to at least 8 characters (synthetic, disposable stands only)."
        _fail(msg)
    return password


def validate_environment(schema: str, database_url: str) -> None:
    """Refuse anything that is not an explicitly opted-in disposable target."""
    if not fixture_enabled():
        _fail(f"Set {FIXTURE_ENV}=1 before running the large-plan fixture.")
    if not SCHEMA_PATTERN.fullmatch(schema):
        _fail("Schema must match rc_perf[a-z0-9_]* — never seed a shared or production schema.")
    if os.environ.get("KEYCLOAK_ENABLED", "false").strip().lower() not in {"0", "false", "no"}:
        _fail("The fixture is for isolated local-auth stands: set KEYCLOAK_ENABLED=false.")
    url = make_url(database_url)
    if url.host not in LOOPBACK_HOSTS:
        _fail(f"Database host must be loopback, got {url.host!r}.")
    database = url.database or ""
    if database not in ALLOWED_DATABASES and not database.startswith("rc_perf"):
        _fail(f"Database {database!r} is not a disposable fixture target.")


def database_url() -> str:
    configured = os.environ.get("DATABASE_URL")
    if configured:
        return configured
    password = os.environ.get("POSTGRES_PASSWORD", "")
    if not password:
        _fail("Set POSTGRES_PASSWORD for the disposable database (no credential in the repo).")
    return (
        f"postgresql+asyncpg://{os.environ.get('POSTGRES_USER', 'postgres')}:{quote_plus(password)}"
        f"@{os.environ.get('POSTGRES_HOST', '127.0.0.1')}:{os.environ.get('POSTGRES_PORT', '16433')}"
        f"/{os.environ.get('POSTGRES_DB', 'rc_perf')}"
    )


def configure_app_environment(schema: str, password: str) -> None:
    """Point the in-process app modules at the disposable schema before import."""
    os.environ["POSTGRES_SCHEMA"] = schema
    os.environ["KEYCLOAK_ENABLED"] = "false"
    os.environ["AUTH_SECRET"] = os.environ.get("AUTH_SECRET", SYNTHETIC_AUTH_SECRET)
    os.environ["AUTH_SEED_ADMIN_EMAIL"] = SYNTHETIC_ADMIN_EMAIL
    os.environ["AUTH_SEED_ADMIN_PASSWORD"] = password
    os.environ["RC_SEED_E2E_FIXTURES"] = "1"
    os.environ["E2E_TEST_PASSWORD"] = password
    os.environ["AUTH_IDENTITY_TTL"] = os.environ.get("AUTH_IDENTITY_TTL", "3600")
    os.environ["AUTH_RATE_LIMIT_MAX"] = os.environ.get("AUTH_RATE_LIMIT_MAX", "1000")
    os.environ.setdefault("BACKEND_CORS_ORIGINS", '["http://127.0.0.1:15100"]')


def _reference_ids() -> dict[str, list[UUID]]:
    from src.renovation.reference_data import REFERENCE_OPTIONS, reference_option_id  # noqa: PLC0415

    grouped: dict[str, list[UUID]] = defaultdict(list)
    for catalog, label in REFERENCE_OPTIONS:
        grouped[catalog].append(reference_option_id(catalog, label))
    return dict(grouped)


def synthetic_row(
    index: int,
    plan_id: UUID,
    asset_ids: list[UUID | None],
    references: dict[str, list[UUID]],
    now: datetime,
) -> dict[str, Any]:
    """One deterministic row: realistic sparse fields plus deliberate invalid data."""
    repair_code = ("BSKR", "VOZR", "SNHZ", "KSZR", "TIAF")[index % 5]
    defect = f"{1_000_000 + index:07d}"
    start = date(2027, 1, 1) + timedelta(days=index % 300)
    duration = 7 + index % 90
    # Every 103rd row has a negative calculated duration (reversed dates).
    end = start - timedelta(days=duration) if index % 103 == 0 else start + timedelta(days=duration)
    code = f"2027_{repair_code}_{defect}_{index % 100:02d}"
    if index % 97 == 0:
        # The composite ID keeps a literal <NULL> so the UI renders the
        # missing-component tint on a real loaded row.
        code = f"2027_{repair_code}_<NULL>_{defect}_{index % 100:02d}"
    if index % 101 == 0:
        code = None
    row: dict[str, Any] = {
        "id": uuid4(),
        "plan_id": plan_id,
        "position": index + 1,
        "asset_id": asset_ids[index % len(asset_ids)],
        "baseline_generation": 1,
        "revision": 0,
        "created_at": now,
        "updated_at": now,
        "work_or_repair_code": code,
        "workshop_name": f"Цех {index % 24:02d}",
        "department_or_installation_name": f"Установка {index % 60:02d}",
        "equipment_class": f"Класс {index % 60:02d}",
        "process_position": f"Позиция {index % 500:04d}",
        "work_description": f"Работа {index % 500:04d}",
        "defect_list_or_bill_of_quantities_number": (f"bad-{index:09d}" if index % 211 == 0 else defect),
        "work_start_date": start,
        "work_end_date": end,
        "work_cost_rub_ex_vat": Decimal(index % 100_000) / 100,
        "total_cost_rub_ex_vat": Decimal(index % 100_000) / 100,
        "work_category_id": references["work_category"][index % len(references["work_category"])],
        "work_type_id": references["work_type"][index % len(references["work_type"])],
        "cost_allocation_type_id": references["cost_allocation"][index % len(references["cost_allocation"])],
        "execution_method_id": references["execution_method"][index % len(references["execution_method"])],
    }
    if index % 3 == 0:
        row["equipment_criticality_group_id"] = references["criticality"][index % len(references["criticality"])]
    if index % 7 == 0:
        for field in BOOLEAN_FIELDS:
            row[field] = index % 14 == 0
    if index % 11 == 0:
        row["labor_hours"] = Decimal(index % 5000) / 100
        row["customer_materials_cost_rub_ex_vat"] = Decimal(index % 9000) / 100
    return row


async def _manifest_exists(connection: AsyncConnection, schema: str) -> bool:
    found = await connection.scalar(
        text("SELECT to_regclass(:name) IS NOT NULL"), {"name": f"{schema}.{MANIFEST_TABLE}"}
    )
    return bool(found)


async def apply(args: argparse.Namespace, url: str) -> dict[str, Any]:
    # Imported after configure_app_environment: app modules read Settings at
    # import time, and no production/developer connection may be constructed.
    from src.database import async_engine, async_session_factory  # noqa: PLC0415
    from src.logistics.models import LOGISTICS_PRICE_KIND  # noqa: PLC0415
    from src.renovation.models import RAsset  # noqa: PLC0415
    from src.renovation.plan import RenovationPlan, RenovationPlanRow, RPlanState  # noqa: PLC0415
    from src.scripts.seed_database import seed  # noqa: PLC0415

    # The DDL connection needs the same search_path as the app modules below:
    # create_all must land in the owned schema, never in `public`.
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": args.schema}})
    try:
        async with engine.begin() as connection:
            exists = await connection.scalar(
                text("SELECT 1 FROM information_schema.schemata WHERE schema_name = :schema"),
                {"schema": args.schema},
            )
            if exists:
                owned = await _manifest_exists(connection, args.schema)
                if not owned:
                    _fail(f"Schema {args.schema} is not owned by this fixture; refusing.")
                if not args.replace:
                    _fail(f"Schema {args.schema} already holds a fixture; pass --replace.")
                await connection.execute(text(f'DROP SCHEMA "{args.schema}" CASCADE'))
            await connection.execute(text(f'CREATE SCHEMA "{args.schema}"'))
            await connection.run_sync(SQLModel.metadata.create_all)
            await connection.run_sync(lambda sync: LOGISTICS_PRICE_KIND.create(sync, checkfirst=True))
    finally:
        await engine.dispose()

    async with async_session_factory() as session:
        # Base catalogs, the four reserved local-auth identities and the small
        # demo plan come from the existing deterministic seed; its own env gate
        # is set by configure_app_environment above.
        await seed(session)

        assets = (await session.exec(select(RAsset))).all()
        asset_ids: list[UUID | None] = [asset.id for asset in assets]
        # A few asset-less drafts are part of the real domain (add-row flow).
        asset_ids[0] = None
        plan = (
            await session.exec(select(RenovationPlan).where(col(RenovationPlan.state) == RPlanState.WORKING))
        ).first()
        if plan is None:
            _fail("Base seed did not create a working renovation plan.")
        await session.execute(  # ty: ignore[deprecated]
            text("DELETE FROM r_plan_rows WHERE plan_id = :plan_id"), {"plan_id": plan.id}
        )
        references = _reference_ids()
        now = datetime.now(UTC)
        for start in range(0, args.target_rows, 5000):
            batch = [
                synthetic_row(index, plan.id, asset_ids, references, now)
                for index in range(start, min(start + 5000, args.target_rows))
            ]
            await session.execute(insert(RenovationPlanRow), batch)  # ty: ignore[deprecated]
        plan.revision = args.target_rows
        session.add(plan)
        await session.execute(  # ty: ignore[deprecated]
            text(
                f'CREATE TABLE "{args.schema}"."{MANIFEST_TABLE}" ('
                "id text PRIMARY KEY, schema_name text NOT NULL, target_rows integer NOT NULL,"
                " created_at timestamptz NOT NULL)"
            )
        )
        await session.execute(  # ty: ignore[deprecated]
            text(
                f'INSERT INTO "{args.schema}"."{MANIFEST_TABLE}"'
                " (id, schema_name, target_rows, created_at) VALUES (:id, :schema, :rows, :now)"
            ),
            {"id": MANIFEST_ID, "schema": args.schema, "rows": args.target_rows, "now": now},
        )
        await session.commit()

    await async_engine.dispose()
    return {
        "schema": args.schema,
        "target_rows": args.target_rows,
        "assets": len(assets),
        "reference_catalogs": len(references),
        "manifest": MANIFEST_ID,
    }


async def verify(args: argparse.Namespace, url: str) -> dict[str, Any]:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            if not await _manifest_exists(connection, args.schema):
                _fail("No fixture marker: refusing to report a tiny/unowned seed as a fixture.")
            marker = (
                await connection.execute(
                    text(f'SELECT schema_name, target_rows FROM "{args.schema}"."{MANIFEST_TABLE}" WHERE id = :id'),
                    {"id": MANIFEST_ID},
                )
            ).one_or_none()
            if marker is None or marker[0] != args.schema:
                _fail("Fixture marker does not match the target schema.")
            count_row = (
                await connection.execute(
                    text(
                        "SELECT"
                        " count(*) FILTER (WHERE p.state = 'working') AS rows,"
                        " count(DISTINCT r.asset_id) AS assets,"
                        " count(*) FILTER (WHERE r.work_or_repair_code LIKE '%<NULL>%') AS missing,"
                        " count(*) FILTER (WHERE r.work_start_date > r.work_end_date) AS invalid_dates,"
                        " count(*) FILTER (WHERE length(coalesce("
                        " r.defect_list_or_bill_of_quantities_number, '')) != 7) AS invalid_codes"
                        f' FROM "{args.schema}".r_plan_rows r'
                        f' JOIN "{args.schema}".r_plans p ON p.id = r.plan_id'
                    )
                )
            ).one()
    finally:
        await engine.dispose()
    rows = int(count_row[0])
    ok = rows >= args.min_rows and int(count_row[1]) >= 10
    payload = {
        "ok": ok,
        "schema": args.schema,
        "target_rows": int(marker[1]),
        "min_rows": args.min_rows,
        "working_rows": rows,
        "assets_with_rows": int(count_row[1]),
        "missing_component_rows": int(count_row[2]),
        "invalid_date_rows": int(count_row[3]),
        "invalid_code_rows": int(count_row[4]),
    }
    if not ok:
        _fail(f"Fixture discovery gate failed: {json.dumps(payload, ensure_ascii=False)}")
    return payload


async def remove(args: argparse.Namespace, url: str) -> dict[str, Any]:
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            if not await _manifest_exists(connection, args.schema):
                _fail("No fixture marker: refusing to drop an unowned schema.")
            marker = (
                await connection.execute(
                    text(f'SELECT schema_name FROM "{args.schema}"."{MANIFEST_TABLE}" WHERE id = :id'),
                    {"id": MANIFEST_ID},
                )
            ).one_or_none()
            if marker is None or marker[0] != args.schema:
                _fail("Fixture marker does not match the target schema; nothing dropped.")
            await connection.execute(text(f'DROP SCHEMA "{args.schema}" CASCADE'))
    finally:
        await engine.dispose()
    return {"removed": True, "schema": args.schema}


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    sub = result.add_subparsers(dest="mode", required=True)
    apply_parser = sub.add_parser("apply", help="create the disposable schema and large plan")
    apply_parser.add_argument("--schema", default="rc_perf_b1")
    apply_parser.add_argument("--target-rows", type=int, default=94_000)
    apply_parser.add_argument("--replace", action="store_true", help="drop a previously marked fixture")
    verify_parser = sub.add_parser("verify", help="discovery gate: fail on a tiny or unowned seed")
    verify_parser.add_argument("--schema", default="rc_perf_b1")
    verify_parser.add_argument("--min-rows", type=int, default=90_000)
    remove_parser = sub.add_parser("remove", help="drop the marked fixture schema only")
    remove_parser.add_argument("--schema", default="rc_perf_b1")
    return result


def main() -> None:
    args = parser().parse_args()
    url = database_url()
    validate_environment(args.schema, url)
    if args.mode == "apply":
        if args.target_rows < 1:
            _fail("--target-rows must be positive")
        password = fixture_password()
        configure_app_environment(args.schema, password)
        payload = asyncio.run(apply(args, url))
    elif args.mode == "verify":
        payload = asyncio.run(verify(args, url))
    else:
        payload = asyncio.run(remove(args, url))
    print(json.dumps(payload, ensure_ascii=False, indent=2))  # harness output


if __name__ == "__main__":
    main()
