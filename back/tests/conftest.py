"""Shared fixtures for ReportCollector tests."""

import json
import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, AsyncGenerator
from urllib.parse import urlparse

import pytest
from alembic import command
from alembic.config import Config
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from sqlmodel.ext.asyncio.session import AsyncSession

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from src.auth.models import User

# Env vars must be set before the first src.* import, because src.database
# caches settings at module level.
# POSTGRES_HOST defaults to the raw loopback IP, not `localhost`: on Windows
# `localhost` resolves to ::1 first and Docker Desktop swallows that connection
# attempt until the TCP retransmission timeout (~21 s per fresh connection),
# which turns every test that opens pooled connections into a timing flake.
os.environ.setdefault("AUTH_SECRET", "test-secret-that-is-at-least-32-characters-long")
os.environ.setdefault("AUTH_IDENTITY_TTL", "3600")
os.environ.setdefault("AUTH_SEED_ADMIN_EMAIL", "admin@example.ru")
os.environ.setdefault("AUTH_SEED_ADMIN_PASSWORD", "AdminPassword123")
os.environ.setdefault("POSTGRES_USER", "postgres")
os.environ.setdefault("POSTGRES_PASSWORD", "strong_password")
os.environ.setdefault("POSTGRES_DB", "dwh")
os.environ.setdefault("POSTGRES_HOST", "127.0.0.1")
os.environ.setdefault("POSTGRES_PORT", "5432")
os.environ.setdefault("POSTGRES_SCHEMA", "rc")
os.environ.setdefault("BACKEND_CORS_ORIGINS", '["http://localhost:5000","http://127.0.0.1:5000"]')
os.environ.setdefault("TEST_DATABASE_URL", "postgresql+asyncpg://postgres:strong_password@127.0.0.1:5432/dwh")
os.environ.setdefault("TEST_SCHEMA", "rc_test")
# The «Логистика» main table has FKs into the corporate dictionaries. Tests use
# their OWN schema for them (created by `_ensure_test_dict`), never the real
# `dict` of the developer's database.
os.environ.setdefault("LOGISTICS_DICT_SCHEMA", os.environ["TEST_SCHEMA"])
os.environ.setdefault("LOGISTICS_RAW_SCHEMA", os.environ["TEST_SCHEMA"])
os.environ.setdefault("MAPPINGS_DICT_SCHEMA", os.environ["TEST_SCHEMA"])
COLLAB_BACKEND = os.environ.get("TEST_COLLAB_BACKEND", "memory")
if COLLAB_BACKEND not in {"memory", "valkey"}:
    message = "TEST_COLLAB_BACKEND must be memory or valkey"
    raise pytest.UsageError(message)
os.environ["VALKEY_URL"] = os.environ.get("TEST_VALKEY_URL", "") if COLLAB_BACKEND == "valkey" else ""

TEST_DATABASE_URL = os.environ["TEST_DATABASE_URL"]
# Normalize an explicitly provided URL to the loopback IP for the same reason;
# `127.0.0.1` behaves identically to `localhost` on Linux CI.
TEST_DATABASE_URL = TEST_DATABASE_URL.replace("@localhost:", "@127.0.0.1:")
TEST_SCHEMA = os.environ["TEST_SCHEMA"]
# `test_migrations.py` builds and drops its OWN schema: it exercises the real
# migration chain, so it must own the schema it rewrites. Sharing the session
# schema would make it drop the tables the other tests' transaction still holds.
MIGRATION_SCHEMA = f"{TEST_SCHEMA}_migrations"
BACKEND_DIR = Path(__file__).resolve().parents[1]
if not TEST_SCHEMA.startswith("rc_test") or not TEST_SCHEMA.replace("_", "").isalnum():
    message = "TEST_SCHEMA must be a dedicated rc_test* schema"
    raise pytest.UsageError(message)


def pytest_configure(config: pytest.Config) -> None:
    """Register the marker that switches `db_session` to the migration schema."""
    config.addinivalue_line(
        "markers",
        "migration_schema: the test rewrites the schema itself and needs a real "
        "database with no long-lived transaction (see db_session)",
    )
    config.addinivalue_line(
        "markers",
        "real_schema: the test needs real, cross-connection visible commits "
        "(concurrency/rollback/outbox); it gets a schema rebuilt per test",
    )
    config.addinivalue_line(
        "markers",
        "slow: measurement benchmark (tracemalloc/RSS/wall time); deselected "
        "in the default run and executed by the nightly heavy suite",
    )


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
async def test_engine():
    """Test session engine: model metadata registered, schema created per-test."""
    from src.auth import models as _auth_models  # noqa: F401
    from src.collab import models as _collab_models  # noqa: F401
    from src.raw_materials import models as _raw_materials_models  # noqa: F401

    engine = create_async_engine(
        TEST_DATABASE_URL,
        connect_args={"server_settings": {"search_path": TEST_SCHEMA}},
        pool_pre_ping=True,
    )
    yield engine
    await engine.dispose()


async def _seed_session(session: AsyncSession) -> None:
    """Minimal «Сырьё» dataset: users, arms, periods, prices, rows."""
    from src.auth.constants import RAW_MATERIALS_PROJECT_KEY, RAW_MATERIALS_PROJECT_NAME
    from src.auth.models import Project, ProjectRole, User, UserRole
    from src.raw_materials.models import (
        AssetRawMaterial,
        DeliveryBasis,
        MaterialMovement,
        MovementPeriod,
        RawMaterial,
        RawMaterialAsset,
        RawMaterialPrice,
    )

    now = datetime.now(UTC)
    project = Project(key=RAW_MATERIALS_PROJECT_KEY, name=RAW_MATERIALS_PROJECT_NAME)
    session.add(project)
    await session.flush()

    admin = User(
        email="admin@example.ru",
        name="Admin User",
        created_at=now,
        updated_at=now,
    )
    session.add(admin)
    await session.flush()
    session.add(
        UserRole(
            user_id=admin.id,
            project_id=project.id,
            role=ProjectRole.ADMIN,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
    )

    assets = {name: RawMaterialAsset(name=name, created_at=now, updated_at=now) for name in ["СНХЗ", "БСЗ", "ВОС"]}
    for asset in assets.values():
        session.add(asset)
    await session.flush()

    materials = {name: RawMaterial(name=name, created_at=now, updated_at=now) for name in ["Аммиак", "Метанол"]}
    for material in materials.values():
        session.add(material)
    await session.flush()

    arm_by_key: dict[tuple[str, str], AssetRawMaterial] = {}
    for asset_name, material_name in [
        ("СНХЗ", "Аммиак"),
        ("СНХЗ", "Метанол"),
        ("БСЗ", "Аммиак"),
        ("ВОС", "Метанол"),
    ]:
        arm = AssetRawMaterial(
            asset_id=assets[asset_name].id,
            raw_material_id=materials[material_name].id,
            created_at=now,
            updated_at=now,
        )
        session.add(arm)
        arm_by_key[(asset_name, material_name)] = arm
    await session.flush()

    for month in [date(2026, 8, 1), date(2026, 9, 1)]:
        session.add(MovementPeriod(report_month=month))

    for basis in ["FOB", "FCA"]:
        session.add(DeliveryBasis(name=basis, created_at=now, updated_at=now))
    await session.flush()

    for (_, _), arm in arm_by_key.items():
        session.add(
            RawMaterialPrice(
                asset_raw_material_id=arm.id,
                delivery_basis_id=None,
                fact_2025=1.0,
                business_plan_quantity_tons=100.0,
                business_plan_usd_per_ton=200.0,
                business_plan_rub_per_ton=20000.0,
                delivery_cost_rub=500.0,
                storage_standard_tons=50.0,
                created_at=now,
                updated_at=now,
            )
        )

    filled_arm = arm_by_key[("СНХЗ", "Аммиак")]
    session.add(
        MaterialMovement(
            asset_raw_material_id=filled_arm.id,
            report_month=date(2026, 8, 1),
            demand_plan_tons=100.0,
            consumption_fact_tons=80.0,
            delivery_plan_tons=90.0,
            delivery_fact_tons=70.0,
            balance_start_tons=10.0,
            balance_on_site_tons=5.0,
            balance_in_transit_tons=2.0,
            balance_end_tons=1.0,
            deviation_reason="Недопоставка",
            created_at=now,
            updated_at=now - timedelta(hours=1),
        )
    )
    for (_, _), arm in arm_by_key.items():
        if arm.id == filled_arm.id:
            continue
        session.add(
            MaterialMovement(
                asset_raw_material_id=arm.id,
                report_month=date(2026, 8, 1),
                created_at=now,
                updated_at=now,
            )
        )
    for (_, _), arm in arm_by_key.items():
        session.add(
            MaterialMovement(
                asset_raw_material_id=arm.id,
                report_month=date(2026, 9, 1),
                created_at=now,
                updated_at=now,
            )
        )
    await _seed_renovation(session, now=now, admin=admin)
    await _seed_kppk(session, now=now, admin=admin)
    await _seed_logistics(session, now=now, admin=admin)
    await _seed_mappings(session, now=now, admin=admin)
    await session.commit()


async def _seed_renovation(session: AsyncSession, *, now: datetime, admin: User) -> None:
    """Renovation seed: project, assets, reference values, admin role, working plan."""
    from decimal import Decimal

    from src.auth.models import Project
    from src.renovation.constants import R_ASSETS, RENOVATION_PROJECT_KEY, RENOVATION_PROJECT_NAME
    from src.renovation.models import RAsset, RProjectRole, RUserRole
    from src.renovation.plan import RenovationPlan, RenovationPlanRow, RenovationReferenceValue, RPlanState
    from src.renovation.reference_data import REFERENCE_OPTIONS, reference_option_id

    project = Project(key=RENOVATION_PROJECT_KEY, name=RENOVATION_PROJECT_NAME)
    session.add(project)
    await session.flush()
    session.add(
        RUserRole(
            user_id=admin.id,
            project_id=project.id,
            role=RProjectRole.ADMIN,
            is_active=True,
            created_at=now,
            updated_at=now,
            updater_user_id=None,
        )
    )

    assets = {repair_code: RAsset(code=repair_code, name=name, created_at=now) for _, repair_code, name in R_ASSETS}
    for asset in assets.values():
        session.add(asset)
    await session.flush()

    for catalog, label in REFERENCE_OPTIONS:
        value = RenovationReferenceValue(
            id=reference_option_id(catalog, label),
            catalog=catalog,
            label=label,
        )
        session.add(value)
    await session.flush()

    working = RenovationPlan(
        project_id=project.id,
        state=RPlanState.WORKING,
        baseline_generation=1,
        created_at=now,
        created_by="seed",
        updated_at=now,
        updater_user_id=None,
    )
    session.add(working)
    await session.flush()

    # Positions are 1-based everywhere in production: the Excel seed reads the
    # «№ п/п» column and add_row starts at 1. Keep the fixture on the same
    # base — the UI shows the stored position verbatim («№» column).
    for position, (code, defect, d1, d2) in enumerate(
        [
            ("bsk", "1382467", Decimal(10), Decimal(20)),
            ("vos", "2247000", Decimal(5), Decimal(7)),
        ],
        start=1,
    ):
        # work_or_repair_code is a plain typed value now (the generator is off): the fixture
        # stores the codes a real plan carries, like the Excel seed does.
        repair_code = next(rc for asset_code, rc, _ in R_ASSETS if asset_code == code).upper()
        session.add(
            RenovationPlanRow(
                plan_id=working.id,
                asset_id=assets[repair_code].id,
                position=position,
                baseline_generation=1,
                revision=0,
                created_at=now,
                updated_at=now,
                updater_user_id=None,
                work_or_repair_code=f"2027_{repair_code}_1.1.1_{defect}",
                process_position="Шкаф ПЛК" if code == "bsk" else "Насос НК",
                bpof_section="Ремонтный бюджет",
                work_category_id=reference_option_id("work_category", "Остановочный капитальный ремонт"),
                work_type_id=reference_option_id("work_type", "ТР"),
                cost_allocation_type_id=reference_option_id("cost_allocation", "OPEX"),
                execution_method_id=reference_option_id("execution_method", "Собственные силы"),
                defect_list_or_bill_of_quantities_number=defect,
                work_start_date=date(2027, 1, 1),
                work_end_date=date(2027, 1, 31),
                work_cost_rub_ex_vat=d1,
                customer_materials_cost_rub_ex_vat=d2,
                lotting_activity_direction_code="1.1.1.",
            )
        )
    # The production seed materializes the calculated fields after importing the
    # plan; mirror that so the fixture rows carry the same derived values.
    from src.renovation.service import recompute_plan_rows

    await session.flush()
    await recompute_plan_rows(session, plan_id=working.id)


@pytest.fixture(scope="session")
async def test_database(test_engine) -> None:
    """
    Build the schema ONCE per session; every test then runs in a rolled-back transaction.

    Recreating the schema per test (`DROP SCHEMA` + `alembic upgrade head` + seed)
    cost ~8 s per test — more than the whole suite spends on real assertions — so
    the schema, the migrations and the seed now happen once here.

    Isolation is unchanged: each test gets an outer transaction that is rolled back
    in its teardown, so nothing a test writes survives it. Safe because
    - the locks are `pg_advisory_xact_lock`, released with the transaction;
    - the read caches are cleared per test (the seeded rows get fresh ids);
    - every connection in the suite is injected from the test session — nothing
      reads the schema through a separate connection/transaction.
    Tests are therefore SINGLE-threaded by contract: `drop_tables`/`adopt_baseline`
    in `test_migrations.py` own a throwaway schema and do not touch this one.
    """
    async with test_engine.begin() as conn:
        await conn.execute(text(f'DROP SCHEMA IF EXISTS "{TEST_SCHEMA}" CASCADE'))
        await conn.execute(text(f'CREATE SCHEMA "{TEST_SCHEMA}"'))
        await _ensure_test_dict(conn)
        config = Config(str(BACKEND_DIR / "alembic.ini"))
        config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
        config.attributes["connection"] = conn.sync_connection
        await conn.run_sync(lambda _: command.upgrade(config, "head"))


# The external «Логистика» dictionaries this suite creates in the TEST schema.
# They are fixtures (never the real `dict`): the `real_schema` teardown keeps
# them, so a rates test that runs after a committed-transaction test still finds
# its reference rows.
_TEST_DICT_TABLES = (
    "orgs",
    "countries",
    "transport_types",
    "vehicle_types",
    "transport_types_vehicle_types",
    "districts",
    "regions",
    "routepoint_types",
    "routepoints",
    "product_groups",
    "uom",
    "products",
    "currencies",
    "planning_currency_rates",
)


async def _ensure_test_dict(conn) -> None:
    """
    Create and seed the external dictionaries in the TEST schema.

    `LOGISTICS_DICT_SCHEMA` points at the test schema (see the env setup at the
    top), so the main table's FKs are enforceable without creating, reading or
    writing the real corporate `dict` schema. The tables are dropped with the
    test schema; the fixed UUIDs let the tests reference their rows.
    """
    statements = (
        (
            "CREATE TABLE IF NOT EXISTS orgs "
            "(id uuid PRIMARY KEY, branch text NULL, shortname text NULL, fullname text NULL, "
            "inn text NULL, prefix_ru text NOT NULL, prefix_en text NULL, "
            "entry_date date NULL, exit_date date NULL, "
            "created_at timestamptz NULL, updated_at timestamptz NULL, "
            "deleted_at timestamptz NULL)"
        ),
        # «Мэппинги» reads product groups, units and organizations from the same
        # external schema; the org rows above already serve as «Актив».
        (
            "CREATE TABLE IF NOT EXISTS product_groups "
            "(id uuid PRIMARY KEY, code text NOT NULL, name text NOT NULL, "
            "is_hazardous boolean NOT NULL DEFAULT false, "
            "tariff_nomenclature char(6) NOT NULL DEFAULT '', "
            "parent_id uuid NULL, created_at timestamptz NULL, updated_at timestamptz NULL, "
            "deleted_at timestamptz NULL)"
        ),
        ("CREATE TABLE IF NOT EXISTS currencies (id uuid PRIMARY KEY, str_code text NOT NULL)"),
        (
            "CREATE TABLE IF NOT EXISTS planning_currency_rates "
            "(month date NOT NULL, currency_id uuid NOT NULL, rate numeric(18, 4) NOT NULL, "
            "PRIMARY KEY (month, currency_id))"
        ),
        (
            "CREATE TABLE IF NOT EXISTS uom "
            "(id uuid PRIMARY KEY, code varchar(3) NOT NULL, shortname text NOT NULL, "
            "fullname text NOT NULL, parent_id uuid NULL, conv_coeff numeric(9,9) NULL, "
            "created_at timestamptz NULL, updated_at timestamptz NULL, "
            "deleted_at timestamptz NULL)"
        ),
        (
            "CREATE TABLE IF NOT EXISTS products "
            "(id uuid PRIMARY KEY, product_group_id uuid NOT NULL, uom_id uuid NOT NULL, "
            "code text NOT NULL, fullname text NOT NULL, "
            "created_at timestamptz NULL, updated_at timestamptz NULL, "
            "deleted_at timestamptz NULL, "
            "UNIQUE (product_group_id, uom_id))"
        ),
        # A test schema left over from an earlier run keeps its old columns;
        # add the corporate fields in place before any INSERT references them.
        "ALTER TABLE orgs ADD COLUMN IF NOT EXISTS branch text",
        "ALTER TABLE orgs ADD COLUMN IF NOT EXISTS inn text",
        "ALTER TABLE orgs ADD COLUMN IF NOT EXISTS prefix_en text",
        "ALTER TABLE orgs ADD COLUMN IF NOT EXISTS entry_date date",
        "ALTER TABLE orgs ADD COLUMN IF NOT EXISTS exit_date date",
        "ALTER TABLE orgs ADD COLUMN IF NOT EXISTS created_at timestamptz",
        "ALTER TABLE orgs ADD COLUMN IF NOT EXISTS updated_at timestamptz",
        "ALTER TABLE uom ADD COLUMN IF NOT EXISTS parent_id uuid",
        "ALTER TABLE uom ADD COLUMN IF NOT EXISTS conv_coeff numeric(9,9)",
        "ALTER TABLE uom ADD COLUMN IF NOT EXISTS code varchar(3)",
        "ALTER TABLE uom ADD COLUMN IF NOT EXISTS fullname text",
        "ALTER TABLE uom ADD COLUMN IF NOT EXISTS created_at timestamptz",
        "ALTER TABLE uom ADD COLUMN IF NOT EXISTS updated_at timestamptz",
        "ALTER TABLE product_groups ADD COLUMN IF NOT EXISTS created_at timestamptz",
        "ALTER TABLE product_groups ADD COLUMN IF NOT EXISTS updated_at timestamptz",
        "ALTER TABLE product_groups ADD COLUMN IF NOT EXISTS is_hazardous boolean DEFAULT false",
        "ALTER TABLE product_groups ADD COLUMN IF NOT EXISTS tariff_nomenclature char(6) DEFAULT ''",
        "ALTER TABLE products ADD COLUMN IF NOT EXISTS created_at timestamptz",
        "ALTER TABLE products ADD COLUMN IF NOT EXISTS updated_at timestamptz",
        (
            "CREATE TABLE IF NOT EXISTS countries "
            "(id uuid PRIMARY KEY, shortname text NOT NULL, fullname text NULL, "
            "alpha2 text NULL, alpha3 text NULL, sng boolean NULL, ts boolean NULL, "
            "brics boolean NULL, eu boolean NULL, deleted_at timestamptz NULL)"
        ),
        (
            "CREATE TABLE IF NOT EXISTS transport_types "
            "(id uuid PRIMARY KEY, shortname text NOT NULL, deleted_at timestamptz NULL)"
        ),
        (
            "CREATE TABLE IF NOT EXISTS vehicle_types "
            "(id uuid PRIMARY KEY, name text NOT NULL, deleted_at timestamptz NULL)"
        ),
        (
            "CREATE TABLE IF NOT EXISTS transport_types_vehicle_types "
            "(transport_type_id uuid NOT NULL, vehicle_type_id uuid NOT NULL, "
            "deleted_at timestamptz NULL, PRIMARY KEY (transport_type_id, vehicle_type_id))"
        ),
        (
            "CREATE TABLE IF NOT EXISTS districts "
            "(id uuid PRIMARY KEY, shortname text NOT NULL, fullname text NOT NULL, "
            "deleted_at timestamptz NULL)"
        ),
        (
            "CREATE TABLE IF NOT EXISTS regions "
            "(id uuid PRIMARY KEY, code char(3) NOT NULL, shortname text NOT NULL, "
            "fullname text NOT NULL, district_id uuid NULL, deleted_at timestamptz NULL)"
        ),
        (
            "CREATE TABLE IF NOT EXISTS routepoint_types "
            "(id uuid PRIMARY KEY, name text NOT NULL, deleted_at timestamptz NULL)"
        ),
        (
            "CREATE TABLE IF NOT EXISTS routepoints "
            "(id uuid PRIMARY KEY, name text NOT NULL, code text NOT NULL DEFAULT '', "
            "routepoint_type_id uuid NULL, transport_type_id uuid NULL, country_id uuid NULL, "
            "region_id uuid NULL, city text NULL, city_district text NULL, settlement text NULL, "
            "station text NULL, port text NULL, address text NULL, deleted_at timestamptz NULL)"
        ),
        (
            "INSERT INTO orgs "
            "(id, branch, shortname, fullname, inn, prefix_ru, prefix_en, entry_date, exit_date, created_at, updated_at) VALUES "
            "('00000000-0000-0000-0000-000000000101', 'БСК', 'БСК', 'АО «Башкирская содовая компания»', '0000000000', 'БСК', 'BSK', '2020-01-01', NULL, now(), now()), "
            "('00000000-0000-0000-0000-000000000102', 'Сода', 'Сода', 'АО «Сода»', '1111111111', 'Сода', 'SODA', '2020-01-01', NULL, now(), now()), "
            "('00000000-0000-0000-0000-000000000103', 'Архив', 'Архивный актив', 'АО «Архив»', '2222222222', 'Архив', 'ARH', '2020-01-01', '2024-01-01', now(), now()), "
            "('00000000-0000-0000-0000-000000000105', 'МИНУДОБР', 'МИНУДОБР', 'АО «Минудобрения»', '3333333333', 'МИНУДОБР', 'MIN', '2021-01-01', NULL, now(), now()) "
            "ON CONFLICT (id) DO NOTHING"
        ),
        ("UPDATE orgs SET deleted_at = now() WHERE id = '00000000-0000-0000-0000-000000000103'"),
        (
            "INSERT INTO countries (id, shortname, fullname, alpha2, alpha3, sng, ts, brics, eu) VALUES "
            "('00000000-0000-0000-0000-000000000201', 'Россия', 'Российская Федерация', 'RU', 'RUS', false, false, true, false), "
            "('00000000-0000-0000-0000-000000000202', 'Беларусь', 'Республика Беларусь', 'BY', 'BLR', true, true, false, false), "
            "('00000000-0000-0000-0000-000000000203', 'Германия', 'ФРГ', 'DE', 'DEU', false, false, false, true), "
            "('00000000-0000-0000-0000-000000000204', 'Архивная страна', 'Архив', 'XX', 'XXX', false, false, false, false) "
            "ON CONFLICT (id) DO NOTHING"
        ),
        ("UPDATE countries SET deleted_at = now() WHERE id = '00000000-0000-0000-0000-000000000204'"),
        (
            "INSERT INTO transport_types (id, shortname) VALUES "
            "('00000000-0000-0000-0000-000000000301', 'Автомобильный'), "
            "('00000000-0000-0000-0000-000000000302', 'Железнодорожный'), "
            "('00000000-0000-0000-0000-000000000303', 'Морской'), "
            "('00000000-0000-0000-0000-000000000304', 'Архивный') "
            "ON CONFLICT (id) DO NOTHING"
        ),
        ("UPDATE transport_types SET deleted_at = now() WHERE id = '00000000-0000-0000-0000-000000000304'"),
        (
            "INSERT INTO vehicle_types (id, name) VALUES "
            "('00000000-0000-0000-0000-000000000401', 'Тент'), "
            "('00000000-0000-0000-0000-000000000402', 'Рефрижератор'), "
            "('00000000-0000-0000-0000-000000000403', 'Полувагон') "
            "ON CONFLICT (id) DO NOTHING"
        ),
        (
            "INSERT INTO transport_types_vehicle_types "
            "(transport_type_id, vehicle_type_id) VALUES "
            "('00000000-0000-0000-0000-000000000301', '00000000-0000-0000-0000-000000000401'), "
            "('00000000-0000-0000-0000-000000000301', '00000000-0000-0000-0000-000000000402'), "
            "('00000000-0000-0000-0000-000000000302', '00000000-0000-0000-0000-000000000403') "
            "ON CONFLICT DO NOTHING"
        ),
        (
            "INSERT INTO districts (id, shortname, fullname) VALUES "
            "('00000000-0000-0000-0000-000000000901', 'ЦФО', 'Центральный федеральный округ'), "
            "('00000000-0000-0000-0000-000000000902', 'ПФО', 'Приволжский федеральный округ') "
            "ON CONFLICT (id) DO NOTHING"
        ),
        (
            "INSERT INTO regions (id, code, shortname, fullname, district_id) VALUES "
            "('00000000-0000-0000-0000-000000000911', '001', 'Москва', 'г. Москва', '00000000-0000-0000-0000-000000000901'), "
            "('00000000-0000-0000-0000-000000000912', '002', 'Московская область', 'Московская область', '00000000-0000-0000-0000-000000000901'), "
            "('00000000-0000-0000-0000-000000000913', '012', 'Республика Татарстан', 'Республика Татарстан', '00000000-0000-0000-0000-000000000902'), "
            "('00000000-0000-0000-0000-000000000914', '013', 'Архивный субъект', 'Архив', '00000000-0000-0000-0000-000000000902') "
            "ON CONFLICT (id) DO NOTHING"
        ),
        ("UPDATE regions SET deleted_at = now() WHERE id = '00000000-0000-0000-0000-000000000914'"),
        (
            "INSERT INTO routepoint_types (id, name) VALUES "
            "('00000000-0000-0000-0000-000000000921', 'Станция'), "
            "('00000000-0000-0000-0000-000000000922', 'Порт'), "
            "('00000000-0000-0000-0000-000000000923', 'Архивный тип') "
            "ON CONFLICT (id) DO NOTHING"
        ),
        ("UPDATE routepoint_types SET deleted_at = now() WHERE id = '00000000-0000-0000-0000-000000000923'"),
        (
            "INSERT INTO routepoints (id, name, code, routepoint_type_id, transport_type_id, "
            "country_id, region_id, city, city_district, settlement, station, port, address) VALUES "
            "('00000000-0000-0000-0000-000000000931', 'Москва, станция', '770000', "
            "'00000000-0000-0000-0000-000000000921', '00000000-0000-0000-0000-000000000302', "
            "'00000000-0000-0000-0000-000000000201', '00000000-0000-0000-0000-000000000911', "
            "'Москва', '', '', 'Москва-Пассажирская', '', ''), "
            "('00000000-0000-0000-0000-000000000932', 'Санкт-Петербург, порт', '780000', "
            "'00000000-0000-0000-0000-000000000922', '00000000-0000-0000-0000-000000000303', "
            "'00000000-0000-0000-0000-000000000201', NULL, "
            "'Санкт-Петербург', '', '', '', 'Большой порт', ''), "
            "('00000000-0000-0000-0000-000000000933', 'Минск, терминал', '', "
            "'00000000-0000-0000-0000-000000000921', '00000000-0000-0000-0000-000000000301', "
            "'00000000-0000-0000-0000-000000000202', NULL, "
            "'Минск', '', '', '', '', 'ул. Ленина, 1'), "
            "('00000000-0000-0000-0000-000000000934', 'Архивный пункт', '990000', "
            "'00000000-0000-0000-0000-000000000921', '00000000-0000-0000-0000-000000000301', "
            "'00000000-0000-0000-0000-000000000201', NULL, "
            "'Архив', '', '', '', '', '') "
            "ON CONFLICT (id) DO NOTHING"
        ),
        ("UPDATE routepoints SET deleted_at = now() WHERE id = '00000000-0000-0000-0000-000000000934'"),
        (
            "INSERT INTO product_groups (id, code, name, is_hazardous, tariff_nomenclature, parent_id) VALUES "
            "('00000000-0000-0000-0000-000000000501', '001', 'Аммиак', false, '2111', NULL), "
            "('00000000-0000-0000-0000-000000000502', '002', 'Карбамид', false, '2112', '00000000-0000-0000-0000-000000000501'), "
            "('00000000-0000-0000-0000-000000000503', '003', 'Сода кальцинированная', true, '2113', NULL), "
            "('00000000-0000-0000-0000-000000000504', '004', 'Архивная группа', false, '2114', NULL) "
            "ON CONFLICT (id) DO NOTHING"
        ),
        ("UPDATE product_groups SET deleted_at = now() WHERE id = '00000000-0000-0000-0000-000000000504'"),
        (
            "INSERT INTO currencies (id, str_code) VALUES "
            "('00000000-0000-0000-0000-000000000801', 'USD') "
            "ON CONFLICT (id) DO NOTHING"
        ),
        # Demo USD rates: only months present here may be selected in the
        # «Периоды» filter. All months use 83.90 so existing FX assertions stay
        # deterministic; the source is what makes a month selectable, not its value.
        (
            "INSERT INTO planning_currency_rates (month, currency_id, rate) "
            "SELECT make_date(y, m, 1), '00000000-0000-0000-0000-000000000801', 83.9000 "
            "FROM generate_series(2025, 2027) y CROSS JOIN generate_series(1, 12) m "
            "ON CONFLICT (month, currency_id) DO NOTHING"
        ),
        (
            "INSERT INTO uom (id, code, shortname, fullname, parent_id, conv_coeff, created_at, updated_at) VALUES "
            "('00000000-0000-0000-0000-000000000601', 'ТОН', 'т', 'Тонна', NULL, NULL, now(), now()), "
            "('00000000-0000-0000-0000-000000000602', 'ШТК', 'шт', 'Штука', NULL, NULL, now(), now()), "
            "('00000000-0000-0000-0000-000000000603', 'М3К', 'м³', 'Кубический метр', "
            "'00000000-0000-0000-0000-000000000601', 0.001000000, now(), now()), "
            "('00000000-0000-0000-0000-000000000604', 'АРХ', 'архивная', 'Архивная единица', NULL, NULL, now(), now()) "
            "ON CONFLICT (id) DO NOTHING"
        ),
        ("UPDATE uom SET deleted_at = now() WHERE id = '00000000-0000-0000-0000-000000000604'"),
        (
            "INSERT INTO products (id, product_group_id, uom_id, code, fullname) VALUES "
            "('00000000-0000-0000-0000-000000000701', '00000000-0000-0000-0000-000000000501', '00000000-0000-0000-0000-000000000601', '001-001', 'Аммиак, т'), "
            "('00000000-0000-0000-0000-000000000702', '00000000-0000-0000-0000-000000000501', '00000000-0000-0000-0000-000000000602', '001-002', 'Аммиак, шт'), "
            "('00000000-0000-0000-0000-000000000703', '00000000-0000-0000-0000-000000000502', '00000000-0000-0000-0000-000000000601', '002-001', 'Карбамид, т'), "
            "('00000000-0000-0000-0000-000000000704', '00000000-0000-0000-0000-000000000503', '00000000-0000-0000-0000-000000000601', '003-001', 'Сода кальцинированная, т') "
            "ON CONFLICT (product_group_id, uom_id) DO NOTHING"
        ),
        # A test schema left over from an earlier run keeps its old columns;
        # add the corporate fields in place instead of assuming fresh DDL.
        "ALTER TABLE orgs ADD COLUMN IF NOT EXISTS branch text",
        "ALTER TABLE orgs ADD COLUMN IF NOT EXISTS inn text",
        "ALTER TABLE orgs ADD COLUMN IF NOT EXISTS prefix_en text",
        "ALTER TABLE orgs ADD COLUMN IF NOT EXISTS entry_date date",
        "ALTER TABLE orgs ADD COLUMN IF NOT EXISTS exit_date date",
        "ALTER TABLE orgs ADD COLUMN IF NOT EXISTS created_at timestamptz",
        "ALTER TABLE orgs ADD COLUMN IF NOT EXISTS updated_at timestamptz",
        "ALTER TABLE uom ADD COLUMN IF NOT EXISTS parent_id uuid",
        "ALTER TABLE uom ADD COLUMN IF NOT EXISTS conv_coeff numeric(9,9)",
        "ALTER TABLE uom ADD COLUMN IF NOT EXISTS code varchar(3)",
        "ALTER TABLE uom ADD COLUMN IF NOT EXISTS fullname text",
        "ALTER TABLE uom ADD COLUMN IF NOT EXISTS created_at timestamptz",
        "ALTER TABLE uom ADD COLUMN IF NOT EXISTS updated_at timestamptz",
        "ALTER TABLE product_groups ADD COLUMN IF NOT EXISTS created_at timestamptz",
        "ALTER TABLE product_groups ADD COLUMN IF NOT EXISTS updated_at timestamptz",
        "ALTER TABLE product_groups ADD COLUMN IF NOT EXISTS is_hazardous boolean DEFAULT false",
        "ALTER TABLE product_groups ADD COLUMN IF NOT EXISTS tariff_nomenclature char(6) DEFAULT ''",
        "ALTER TABLE products ADD COLUMN IF NOT EXISTS created_at timestamptz",
        "ALTER TABLE products ADD COLUMN IF NOT EXISTS updated_at timestamptz",
        "ALTER TABLE countries ADD COLUMN IF NOT EXISTS created_at timestamptz",
        "ALTER TABLE countries ADD COLUMN IF NOT EXISTS updated_at timestamptz",
        "ALTER TABLE transport_types ADD COLUMN IF NOT EXISTS created_at timestamptz",
        "ALTER TABLE transport_types ADD COLUMN IF NOT EXISTS updated_at timestamptz",
        "ALTER TABLE vehicle_types ADD COLUMN IF NOT EXISTS created_at timestamptz",
        "ALTER TABLE vehicle_types ADD COLUMN IF NOT EXISTS updated_at timestamptz",
    )
    for statement in statements:
        await conn.execute(text(statement))


class _DetachedSession:
    """Stand-in for `db_session` in the migration tests.

    Their rows are already committed, so `commit()`/`close()` are no-ops; the
    calls stay in the test bodies because they used to flush the seed before the
    schema was rewritten. Anything that needs real SQL uses `migration_engine`.
    """

    async def commit(self) -> None:
        return None

    async def close(self) -> None:
        return None


@pytest.fixture
async def my_engine():
    """Provide a plain engine for tests that need REAL, visible transactions.

    Concurrency, rollback and outbox cases open their own sessions and rely on
    commits being visible to other connections — exactly what the per-test
    transaction of `db_session` hides on purpose. Those tests are marked
    `real_schema`: they get a freshly migrated schema and clean up after
    themselves, trading isolation-by-rollback for correctness.
    """
    engine = create_async_engine(
        TEST_DATABASE_URL,
        connect_args={"server_settings": {"search_path": TEST_SCHEMA}},
        pool_pre_ping=True,
        # Its own pool: sharing `test_engine` lets a pooled connection from a
        # rolled-back test answer a query here, and the advisory project lock that
        # connection still holds then blocks the real one.
        poolclass=NullPool,
    )
    yield engine
    await engine.dispose()


@pytest.fixture
async def migration_engine():
    """
    Bind a separate engine to `MIGRATION_SCHEMA` for the migration tests.

    They downgrade, stamp and drop tables for real, so they cannot share the
    schema (and the connection) the ordinary tests' transaction holds — doing so
    blocks every `ALTER TABLE` in the chain waiting for that transaction's locks.
    """
    engine = create_async_engine(
        TEST_DATABASE_URL,
        connect_args={"server_settings": {"search_path": MIGRATION_SCHEMA}},
        pool_pre_ping=True,
    )
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(
    request, test_engine, migration_engine, my_engine, test_database
) -> AsyncGenerator[AsyncSession | _DetachedSession]:
    """
    One test, one transaction: everything is rolled back on teardown.

    The session joins an explicit outer transaction with
    `join_transaction_mode="create_savepoint"`, so a `commit()` inside the code
    under test commits only a SAVEPOINT — the outer transaction still discards it.

    The migration tests need the REAL schema (they downgrade, stamp and drop
    tables), so for them this fixture only prepares a freshly migrated, seeded
    schema and yields `None` — they use `migration_engine` directly.
    """
    # Explicit opt-in, not `request.fixturenames`: the engine is a parameter of this
    # fixture, so every test would look like a special case.
    if request.node.get_closest_marker("migration_schema") is not None:
        # The migration tests rewrite the schema themselves (downgrade, stamp,
        # DROP SCHEMA). They only need a SEEDED schema to start from, so the rows
        # are committed and the connection handed back: holding a transaction the
        # way the ordinary tests do would block every `ALTER TABLE` in the chain.
        async with migration_engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{MIGRATION_SCHEMA}" CASCADE'))
            await conn.execute(text(f'CREATE SCHEMA "{MIGRATION_SCHEMA}"'))
            config = Config(str(BACKEND_DIR / "alembic.ini"))
            config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
            config.attributes["connection"] = conn.sync_connection
            await conn.run_sync(lambda _: command.upgrade(config, "head"))
        factory = async_sessionmaker(migration_engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            await _seed_session(session)
            await session.commit()

        yield _DetachedSession()
        return
    if request.node.get_closest_marker("real_schema") is not None:
        # Real, visible transactions (concurrency/rollback/outbox): rebuild the
        # schema per test exactly like the suite did before the transaction
        # optimisation, and hand out a session over `my_engine`.
        async with test_engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{TEST_SCHEMA}" CASCADE'))
            await conn.execute(text(f'CREATE SCHEMA "{TEST_SCHEMA}"'))
            await _ensure_test_dict(conn)
            config = Config(str(BACKEND_DIR / "alembic.ini"))
            config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
            config.attributes["connection"] = conn.sync_connection
            await conn.run_sync(lambda _: command.upgrade(config, "head"))
        factory = async_sessionmaker(my_engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            await _seed_session(session)
            await session.commit()
            try:
                yield session
            finally:
                await session.close()
                # The rows were committed for real, so they are wiped here — the
                # schema (and its migrations) stays for the next test.
                async with test_engine.begin() as conn:
                    tables = (
                        (
                            await conn.execute(
                                text(
                                    "SELECT tablename FROM pg_tables "
                                    "WHERE schemaname = :schema AND tablename <> 'alembic_version'"
                                ),
                                {"schema": TEST_SCHEMA},
                            )
                        )
                        .scalars()
                        .all()
                    )
                    if tables:
                        # The external «Логистика» dictionaries are TEST FIXTURES
                        # (see `_ensure_test_dict`), not application data: wiping
                        # them here would break every later test that references
                        # one of their rows.
                        keep = set(_TEST_DICT_TABLES)
                        await conn.execute(
                            text(
                                "TRUNCATE TABLE "
                                + ", ".join(f'"{TEST_SCHEMA}"."{name}"' for name in tables if name not in keep)
                                + " RESTART IDENTITY CASCADE"
                            )
                        )
                from src.common.read_cache import clear_read_cache

                clear_read_cache()
        return
    # A connection of its own engine, NOT `test_engine`'s pool: that pool belongs
    # to the tests (one WS test asserts it drains to zero), so the session under
    # test must not occupy a slot there for the whole body.
    connection = await my_engine.connect()
    transaction = await connection.begin()
    session_factory = async_sessionmaker(
        bind=connection,
        class_=AsyncSession,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    async with session_factory() as session:
        await _seed_session(session)
        # The seed must be visible to OTHER connections: several tests open a
        # second session (or the WebSocket/listener path does) and read the same
        # rows. It is committed by the fixture, so the transaction teardown below
        # cannot undo it — those tests clean their own rows, and every test starts
        # from a freshly created schema. Committing here costs nothing: the rows
        # are what the old per-test schema recreation used to produce anyway.
        await session.flush()
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()
            await connection.close()
            # The read caches key on their own data token, which stays correct in
            # production; here the seeded rows are re-created with fresh ids, so a
            # cached set from the previous test would describe rows that no longer
            # exist.
            from src.common.read_cache import clear_read_cache

            clear_read_cache()


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient]:
    """FastAPI test HTTP client with the test DB injected."""
    from src.database import get_session
    from src.main import app

    async def override_get_session() -> AsyncIterator[AsyncSession]:
        try:
            yield db_session
            await db_session.commit()
            from sqlmodel import col, select

            from src.collab.models import OutboxEvent
            from src.collab.store import get_collab_store

            events = (await db_session.exec(select(OutboxEvent).order_by(col(OutboxEvent.id)))).all()
            for event in events:
                await get_collab_store().publish(event.room, event.payload)
                await db_session.delete(event)
            await db_session.commit()
        except BaseException:
            await db_session.rollback()
            raise

    app.dependency_overrides[get_session] = override_get_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.fixture
async def store(isolated_store, db_session):
    """Inspect durable history while using the real configured lease transport."""
    from src.collab.persistence import JournalStore

    return JournalStore(db_session)


@pytest.fixture(autouse=True)
async def isolated_store():
    """Reset only an explicitly opted-in disposable Valkey DB, never the app DB."""
    from valkey.asyncio import Valkey

    from src.collab.store import ValkeyStore, get_collab_store
    from src.collab.ws import get_room_manager

    get_collab_store.cache_clear()
    get_room_manager.cache_clear()
    manager = get_room_manager()
    if COLLAB_BACKEND == "valkey":
        url = os.environ["VALKEY_URL"]
        if urlparse(url).path != "/15" or os.environ.get("TEST_VALKEY_RESET") != "1":
            pytest.fail("Real-store suite requires disposable TEST_VALKEY_URL ending in /15 and TEST_VALKEY_RESET=1")
    instance = get_collab_store()
    cleanup = Valkey.from_url(os.environ["VALKEY_URL"]) if isinstance(instance, ValkeyStore) else None
    if cleanup is not None:
        await cleanup.flushdb()
    try:
        yield instance
    finally:
        if cleanup is not None:
            await cleanup.flushdb()
            await cleanup.aclose()
        # Drop delayed presence flushes before the store: a timer firing after
        # the cache clear would publish through a closed client in the next test.
        await manager.shutdown()
        await instance.close()
        get_collab_store.cache_clear()
        get_room_manager.cache_clear()


async def _seed_logistics(session: AsyncSession, *, now: datetime, admin: User) -> None:
    """«Логистика» seed: the project row (if a real-schema test truncated it) and the admin role."""
    from sqlmodel import col, select

    from src.auth.models import Project, ProjectRole, UserRole
    from src.logistics.constants import LOGISTICS_PROJECT_KEY, LOGISTICS_PROJECT_NAME

    project = (await session.exec(select(Project).where(col(Project.key) == LOGISTICS_PROJECT_KEY))).one_or_none()
    if project is None:
        # Migration 0032 creates the project in a fresh schema; a `real_schema`
        # test truncates every table afterwards, so the shared seed must be able
        # to restore it as well.
        project = Project(key=LOGISTICS_PROJECT_KEY, name=LOGISTICS_PROJECT_NAME, created_at=now)
        session.add(project)
        await session.flush()
    session.add(
        UserRole(
            user_id=admin.id,
            project_id=project.id,
            role=ProjectRole.ADMIN,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
    )


async def _seed_mappings(session: AsyncSession, *, now: datetime, admin: User) -> None:
    """«Мэппинги» seed: the project row and the admin role (no authored rows)."""
    from sqlmodel import col, select

    from src.auth.models import Project, ProjectRole, UserRole
    from src.mappings.constants import MAPPINGS_PROJECT_KEY, MAPPINGS_PROJECT_NAME

    project = (await session.exec(select(Project).where(col(Project.key) == MAPPINGS_PROJECT_KEY))).one_or_none()
    if project is None:
        project = Project(key=MAPPINGS_PROJECT_KEY, name=MAPPINGS_PROJECT_NAME, created_at=now)
        session.add(project)
        await session.flush()
    session.add(
        UserRole(
            user_id=admin.id,
            project_id=project.id,
            role=ProjectRole.ADMIN,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
    )


async def _seed_kppk(session: AsyncSession, *, now: datetime, admin: User) -> None:
    """КППК seed: project, admin role, ДЗО and a few products/links for the matrix."""
    from src.auth.models import Project, ProjectRole, UserRole
    from src.kppk.constants import KPPK_PROJECT_KEY, KPPK_PROJECT_NAME
    from src.kppk.models import KppkOrg, KppkOrgProduct, KppkProduct, KppkRaw

    project = Project(key=KPPK_PROJECT_KEY, name=KPPK_PROJECT_NAME, created_at=now)
    session.add(project)
    await session.flush()
    session.add(
        UserRole(
            user_id=admin.id,
            project_id=project.id,
            role=ProjectRole.ADMIN,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
    )
    # Source numbers stand for raw.kppk_d_org.id; reads sort by name, so
    # «Березниковский…» (1) leads «СНХЗ» (2).
    orgs = {
        name: KppkOrg(code=code, name=name, num=num, created_at=now, updated_at=now, updater_user_id=None)
        for code, name, num in [
            ("БСЗ", "АО «Березниковский содовый завод»", 1),
            ("СНХЗ", "АО «СНХЗ»", 2),
        ]
    }
    for org in orgs.values():
        session.add(org)
    await session.flush()
    # Source numbers mirror the dictionary order; «Сода ... А» stands for a
    # product the matrix brought in without a number (NULL sorts last).
    products = {
        name: KppkProduct(
            name=name,
            product_num=num,
            created_at=now,
            updated_at=now,
            updater_user_id=None,
        )
        for name, num in [
            ("Сода кальцинированная марки А", None),
            ("Сода кальцинированная марки Б", 2),
            ("Сульфат натрия", 1),
        ]
    }
    for product in products.values():
        session.add(product)
    await session.flush()
    org_products = [
        KppkOrgProduct(
            org_id=orgs["АО «СНХЗ»"].id,
            product_id=products["Сульфат натрия"].id,
            created_at=now,
            updated_at=now,
            updater_user_id=None,
        ),
        KppkOrgProduct(
            org_id=orgs["АО «Березниковский содовый завод»"].id,
            product_id=products["Сода кальцинированная марки Б"].id,
            created_at=now,
            updated_at=now,
            updater_user_id=None,
        ),
    ]
    for link in org_products:
        session.add(link)
    session.add(KppkRaw(name="Резина", raw_num=2, created_at=now, updated_at=now, updater_user_id=None))
    session.add(KppkRaw(name="Каучук", raw_num=1, created_at=now, updated_at=now, updater_user_id=None))
    # «Реализация» rows for the June period of «СНХЗ» (source org id 2). The
    # products are seeded in a deliberately WRONG insertion order: the read must
    # sort them by the «Продуктовые позиции» number, not by the copy's text.

    from sqlmodel import select

    from src.kppk.models import KppkMarket, KppkRealization, KppkRealizationPlan

    # The market dictionary is seeded BY THE MIGRATION (0024 creates «РФ», «ДЗ»,
    # «БЗ» in that order), so the fixture only resolves those codes; «RU»/«KZ» are
    # added because the realization rows reference a market by uuid and the read
    # only needs SOME markets to order the rows by.
    markets = {market.code: market for market in (await session.exec(select(KppkMarket))).all()}
    for code, name in (("RU", "Российская Федерация (RU)"), ("KZ", "Казахстан")):
        if code not in markets:
            market = KppkMarket(code=code, name=name, created_at=now, updated_at=now)
            session.add(market)
            markets[code] = market
    await session.flush()

    # A product the dictionary does not hold: it has no «№» and sorts last. The
    # sources used free text for exactly this case; the dictionary row carries it.
    unnumbered = products.get("Неизвестный продукт")
    if unnumbered is None:
        unnumbered = KppkProduct(name="Неизвестный продукт", created_at=now, updated_at=now, updater_user_id=None)
        session.add(unnumbered)
        await session.flush()

    for product_name, market_code in [
        ("Сода кальцинированная марки Б", "RU"),
        ("Сульфат натрия", "RU"),
        ("Сода кальцинированная марки Б", "KZ"),
        # A product without a «№»: it sorts last.
        ("Неизвестный продукт", "RU"),
    ]:
        product_id = unnumbered.id if product_name == "Неизвестный продукт" else products[product_name].id
        session.add(
            KppkRealizationPlan(
                org_id=orgs["АО «СНХЗ»"].id,
                period_date=date(2026, 6, 1),
                rep_date=date(2026, 6, 30),
                product_id=product_id,
                market_id=markets[market_code].id,
                month_bp_plan=Decimal("10.000"),
            )
        )
        session.add(
            KppkRealization(
                org_id=orgs["АО «СНХЗ»"].id,
                period_date=date(2026, 6, 1),
                rep_date=date(2026, 6, 30),
                product_id=product_id,
                market_id=markets[market_code].id,
                fact=Decimal("1.000"),
            )
        )
    await session.flush()


async def raw_materials_role(db_session: AsyncSession):
    """Return the admin's raw_materials UserRole (the admin now also holds a kppk link)."""
    from sqlmodel import col, select

    from src.auth.constants import RAW_MATERIALS_PROJECT_KEY
    from src.auth.models import Project, UserRole

    return (
        await db_session.exec(
            select(UserRole)
            .join(Project, col(Project.id) == col(UserRole.project_id))
            .where(col(Project.key) == RAW_MATERIALS_PROJECT_KEY)
        )
    ).one()


@pytest.fixture
def presence_expiry():
    """Read expiration without changing store behavior."""
    from valkey.asyncio import Valkey

    from src.collab.store import MemoryStore, room_presence_key

    async def read(instance, room: str, user_id: str) -> float | None:
        from src.collab.store import get_collab_store

        instance = get_collab_store()
        if isinstance(instance, MemoryStore):
            return await instance.presence_expires_at(room, user_id)
        async with Valkey.from_url(os.environ["VALKEY_URL"]) as connection:
            raw = await connection.hget(room_presence_key(room), user_id)
            return json.loads(raw)["expiresAt"] if raw else None

    return read


def signed_identity_headers(
    *,
    email: str | None = None,
    name: str | None = None,
    preferred_username: str | None = None,
    subject: str | None = None,
    issuer: str | None = None,
    given_name: str | None = None,
    family_name: str | None = None,
    email_verified: str | None = None,
    timestamp: int | str | None = None,
) -> dict[str, str]:
    """Build signed identity headers the way the frontend does."""
    from hashlib import sha256
    from hmac import new
    from time import time
    from urllib.parse import quote

    values = {
        "X-ReportCollector-User-Email": email,
        "X-ReportCollector-User-Name": name,
        "X-ReportCollector-User-Sub": subject,
        "X-ReportCollector-User-Issuer": issuer,
        "X-ReportCollector-Preferred-Username": preferred_username,
        "X-ReportCollector-Given-Name": given_name,
        "X-ReportCollector-Family-Name": family_name,
        "X-ReportCollector-Email-Verified": email_verified,
    }
    headers: dict[str, str] = {
        header: quote(value) if value is not None else "" for header, value in values.items() if value is not None
    }
    stamp = str(int(time()) if timestamp is None else timestamp)
    payload = "\n".join([stamp, *(values[header] or "" for header in values)])
    signature = new(os.environ["AUTH_SECRET"].encode(), payload.encode(), sha256).hexdigest()
    headers["X-ReportCollector-Identity-Timestamp"] = stamp
    headers["X-ReportCollector-Identity-Signature"] = signature
    return headers
