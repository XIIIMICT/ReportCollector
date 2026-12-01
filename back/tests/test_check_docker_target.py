"""Host-side Docker gate: fail closed on missing pins/gates, never print secrets."""

from __future__ import annotations

from io import StringIO

import pytest

from src.scripts.check_docker_target import render, resolve_target, validate_image_pin

_BASE = {
    "RC_BACK_IMAGE": "ghcr.io/example/rc-back:v1.2.3",
    "POSTGRES_HOST_DOCKER": "db.example.ru",
    "POSTGRES_PORT": "5432",
    "POSTGRES_DB": "rc_ci",
    "POSTGRES_SCHEMA": "rc_smoke",
}
_SECRET = "FakeSecretMarker123"  # noqa: S105 — deliberately non-secret test marker


def _env(**overrides: str) -> dict[str, str]:
    env = dict(_BASE)
    env.update(overrides)
    return env


def _render(env: dict[str, str], *, mode: str = "seed", destructive: bool = False) -> tuple[int, str, str]:
    out, err = StringIO(), StringIO()
    code = render(env, out, err, mode=mode, destructive=destructive)
    return code, out.getvalue(), err.getvalue()


def test_seed_without_allow_seed_is_refused() -> None:
    code, out, err = _render(_env())
    assert code == 2
    assert "ALLOW_SEED" in err
    assert "REFUSED" in err
    assert "db.example.ru" in out


def test_seed_with_allow_seed_is_accepted() -> None:
    code, out, err = _render(_env(ALLOW_SEED="1"))
    assert code == 0
    assert "OK: gates confirmed" in out
    assert err == ""


def test_destructive_seed_without_explicit_flag_is_refused() -> None:
    code, _out, err = _render(_env(ALLOW_SEED="1"), destructive=True)
    assert code == 2
    assert "ALLOW_DESTRUCTIVE_SEED" in err


def test_destructive_seed_with_both_flags_is_accepted() -> None:
    code, out, err = _render(_env(ALLOW_SEED="1", ALLOW_DESTRUCTIVE_SEED="1"), destructive=True)
    assert code == 0
    assert "seed (destructive)" in out
    assert err == ""


@pytest.mark.parametrize("image", ["", "ghcr.io/example/rc-back", "ghcr.io/example/rc-back:latest", ":latest"])
def test_missing_untagged_or_latest_pin_is_refused(image: str) -> None:
    code, _out, err = _render(_env(RC_BACK_IMAGE=image, ALLOW_SEED="1"))
    assert code == 2
    assert "RC_BACK_IMAGE" in err


def test_latest_tag_with_digest_is_a_valid_pin() -> None:
    assert validate_image_pin(_env(RC_BACK_IMAGE="rc-back:latest@sha256:deadbeef")) == "rc-back:latest@sha256:deadbeef"


@pytest.mark.parametrize(
    "image",
    ["rc-back:v1.2.3", "ghcr.io/example/rc-back:sha-abc1234", "ghcr.io/example/rc-back@sha256:deadbeef"],
)
def test_explicit_tag_or_digest_is_accepted(image: str) -> None:
    code, out, err = _render(_env(RC_BACK_IMAGE=image, ALLOW_SEED="1"))
    assert code == 0
    assert image in out
    assert err == ""


@pytest.mark.parametrize("host", ["postgres", "rc-postgres", "127.0.0.1", "host.docker.internal"])
def test_local_target_without_allow_local_db_is_refused(host: str) -> None:
    code, _out, err = _render(_env(POSTGRES_HOST_DOCKER=host, ALLOW_SEED="1"))
    assert code == 2
    assert "ALLOW_LOCAL_DB=1" in err


@pytest.mark.parametrize("host", ["postgres", "127.0.0.1", "host.docker.internal"])
def test_local_target_with_allow_local_db_is_accepted(host: str) -> None:
    code, out, err = _render(_env(POSTGRES_HOST_DOCKER=host, ALLOW_SEED="1", ALLOW_LOCAL_DB="1"))
    assert code == 0
    assert "OK: gates confirmed" in out
    assert err == ""


def test_migrate_mode_does_not_require_allow_seed() -> None:
    code, out, err = _render(_env(), mode="migrate")
    assert code == 0
    assert "mode          : migrate" in out
    assert err == ""


def test_dsn_target_never_prints_a_password() -> None:
    env = _env(
        DATABASE_URL=f"postgresql+asyncpg://postgres:{_SECRET}@127.0.0.1:16432/rc_ci",
        ALLOW_SEED="1",
        ALLOW_LOCAL_DB="1",
    )
    code, out, err = _render(env)
    assert code == 0
    assert "127.0.0.1" in out
    assert "16432" in out
    assert "rc_ci" in out
    assert _SECRET not in out + err
    assert resolve_target(env).host == "127.0.0.1"


def test_invalid_port_is_refused_without_echoing_the_url() -> None:
    env = _env(DATABASE_URL=f"postgresql://u:{_SECRET}@db.example.ru:notaport/rc_ci", ALLOW_SEED="1")
    code, out, err = _render(env)
    assert code == 2
    assert "invalid port" in err
    assert _SECRET not in out + err
