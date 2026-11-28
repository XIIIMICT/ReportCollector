"""The one-off migration preflight needs no database and prints no credentials."""

from src.scripts.migration_preflight import preflight, resolve_target


def test_local_compose_target_is_refused_without_confirmation(capsys) -> None:
    env = {
        "POSTGRES_HOST": "postgres",
        "POSTGRES_DB": "dwh",
        "POSTGRES_PORT": "5432",
        "POSTGRES_SCHEMA": "rc",
    }
    assert preflight(env) == 2
    output = capsys.readouterr().out
    assert "REFUSED" in output
    assert "postgres" in output
    assert "5432" in output
    assert "rc" in output


def test_local_compose_target_accepted_with_explicit_confirmation(capsys) -> None:
    env = {
        "POSTGRES_HOST": "postgres",
        "POSTGRES_DB": "dwh",
        "POSTGRES_PORT": "5432",
        "POSTGRES_SCHEMA": "rc",
        "ALLOW_LOCAL_DB": "1",
    }
    assert preflight(env) == 0
    output = capsys.readouterr().out
    assert "CONFIRMED" in output
    assert "REFUSED" not in output


def test_explicit_external_host_is_accepted() -> None:
    env = {"POSTGRES_HOST_DOCKER": "db.example.ru", "POSTGRES_PORT": "5432", "POSTGRES_SCHEMA": "rc"}
    target = resolve_target(env)
    assert target.host == "db.example.ru"
    assert not target.is_local_compose
    assert preflight(env) == 0


def test_dsn_target_resolves_without_leaking_a_password(capsys) -> None:
    secret = "UnrelatedFakeValueOnly"  # noqa: S105 — deliberately non-secret test marker
    env = {
        "DATABASE_URL": f"postgresql+asyncpg://postgres:{secret}@127.0.0.1:16432/rc_ci",
        "POSTGRES_PASSWORD": secret,
        "POSTGRES_SCHEMA": "rc_mig_smoke",
    }
    assert preflight(env) == 0
    output = capsys.readouterr().out
    assert "127.0.0.1" in output
    assert "16432" in output
    assert "rc_mig_smoke" in output
    assert secret not in output
