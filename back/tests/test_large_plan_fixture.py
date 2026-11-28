"""Guard and synthetic-shape tests for the disposable large-plan fixture (no DB)."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from src.scripts.seed_large_plan_fixture import (
    BOOLEAN_FIELDS,
    FIXTURE_ENV,
    PASSWORD_ENV,
    fixture_enabled,
    fixture_password,
    synthetic_row,
    validate_environment,
)


@pytest.fixture
def disposable_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(FIXTURE_ENV, "1")
    monkeypatch.setenv("KEYCLOAK_ENABLED", "false")
    monkeypatch.delenv("DATABASE_URL", raising=False)


@pytest.mark.parametrize(
    ("schema", "url", "keycloak"),
    [
        ("rc", "postgresql+asyncpg://postgres:pw@127.0.0.1:5432/rc_ci", "false"),
        ("rc_perf_b1", "postgresql+asyncpg://postgres:pw@db.example.ru:5432/rc_ci", "false"),
        ("rc_perf_b1", "postgresql+asyncpg://postgres:pw@127.0.0.1:5432/rc", "false"),
        ("rc_perf_b1", "postgresql+asyncpg://postgres:pw@127.0.0.1:5432/rc_ci", "true"),
        ("rc_perf-b1", "postgresql+asyncpg://postgres:pw@127.0.0.1:5432/rc_ci", "false"),
    ],
)
def test_guard_refuses_unsafe_targets(
    disposable_env: None,
    monkeypatch: pytest.MonkeyPatch,
    schema: str,
    url: str,
    keycloak: str,
) -> None:
    monkeypatch.setenv("KEYCLOAK_ENABLED", keycloak)
    with pytest.raises(SystemExit):
        validate_environment(schema, url)


def test_guard_requires_explicit_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(FIXTURE_ENV, raising=False)
    assert fixture_enabled() is False
    with pytest.raises(SystemExit):
        validate_environment("rc_perf_b1", "postgresql+asyncpg://postgres:pw@127.0.0.1:5432/rc_ci")


def test_guard_accepts_marked_disposable_schema(disposable_env: None) -> None:
    validate_environment("rc_perf_b1", "postgresql+asyncpg://postgres:pw@127.0.0.1:5432/rc_ci")


def test_fixture_password_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(PASSWORD_ENV, raising=False)
    with pytest.raises(SystemExit):
        fixture_password()
    monkeypatch.setenv(PASSWORD_ENV, "fixture-only-123")
    assert fixture_password() == "fixture-only-123"


def test_synthetic_rows_are_deterministic_and_realistic() -> None:
    plan_id: UUID = uuid4()
    assets: list[UUID | None] = [uuid4() for _ in range(17)]
    assets[0] = None
    references = {
        "work_category": [uuid4() for _ in range(8)],
        "work_type": [uuid4() for _ in range(24)],
        "cost_allocation": [uuid4() for _ in range(3)],
        "execution_method": [uuid4() for _ in range(4)],
        "criticality": [uuid4() for _ in range(4)],
    }
    now = datetime.now(UTC)
    rows = [synthetic_row(index, plan_id, assets, references, now) for index in range(2000)]

    assert len(rows) == 2000
    assert [row["position"] for row in rows] == list(range(1, 2001))
    assert len({row["id"] for row in rows}) == 2000
    codes = [row["work_or_repair_code"] for row in rows]
    assert len({code for code in codes if code is not None}) == sum(code is not None for code in codes)
    assert sum(code is not None and "<NULL>" in code for code in codes) == sum(
        1 for index in range(2000) if index % 97 == 0 and index % 101 != 0
    )
    assert sum(code is None for code in codes) == len(range(0, 2000, 101))
    assert sum(row["work_start_date"] > row["work_end_date"] for row in rows) == len(range(0, 2000, 103))
    assert sum(len(row["defect_list_or_bill_of_quantities_number"]) != 7 for row in rows) == len(range(0, 2000, 211))
    assert {row["asset_id"] for row in rows} == set(assets)
    assert sum(field in rows[0] for field in BOOLEAN_FIELDS) == len(BOOLEAN_FIELDS)
    assert all(field not in rows[1] for field in BOOLEAN_FIELDS)
    assert all(row["work_cost_rub_ex_vat"] >= 0 for row in rows)
    deterministic = synthetic_row(42, plan_id, assets, references, now)
    assert {key: value for key, value in deterministic.items() if key != "id"} == {
        key: value for key, value in rows[42].items() if key != "id"
    }
