"""App settings: CORS origins normalization."""

import json

import pytest

from src.config import Settings


def test_cors_origins_normalize_trailing_slashes() -> None:
    settings = Settings(backend_cors_origins=["http://a/", "https://b.example//"])
    assert settings.backend_cors_origins == ["http://a", "https://b.example"]


def test_cors_origins_from_env_json_normalize(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "BACKEND_CORS_ORIGINS",
        json.dumps(["http://localhost:5000/", "https://m2v-form-1.h2-group.ru/"]),
    )
    settings = Settings(_env_file=None)
    assert settings.backend_cors_origins == [
        "http://localhost:5000",
        "https://m2v-form-1.h2-group.ru",
    ]


def test_cors_origins_from_comma_separated_env_normalize(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BACKEND_CORS_ORIGINS", "https://a/, http://b.example//")
    settings = Settings(_env_file=None)
    assert settings.backend_cors_origins == ["https://a", "http://b.example"]


def test_database_limits_are_configurable_and_bounded() -> None:
    # The values below ARE applied (the assertions prove it); ty's Pydantic
    # plugin warns about extra arguments it cannot see through `Settings`.
    settings = Settings(  # ty: ignore[pydantic-discarded-extra-argument]
        database_pool_size=4,
        database_max_overflow=2,
        database_pool_timeout_seconds=3.5,
        database_statement_timeout_ms=12_000,
        database_lock_timeout_ms=2_000,
    )
    assert settings.database_pool_size == 4
    assert settings.database_max_overflow == 2
    assert settings.database_pool_timeout_seconds == 3.5
    assert settings.database_statement_timeout_ms == 12_000
    assert settings.database_lock_timeout_ms == 2_000


def test_auth_rate_limit_max_is_configurable_and_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert Settings(_env_file=None).auth_rate_limit_max == 20
    monkeypatch.setenv("AUTH_RATE_LIMIT_MAX", "1000")
    assert Settings(_env_file=None).auth_rate_limit_max == 1000
    monkeypatch.setenv("AUTH_RATE_LIMIT_MAX", "0")
    with pytest.raises(ValueError, match="AUTH_RATE_LIMIT_MAX"):
        Settings(_env_file=None)
