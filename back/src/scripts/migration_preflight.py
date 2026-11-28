"""Preflight for one-off Docker migrations: print the target, never credentials."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

# Compose maps the local Postgres under these service names; every other host is
# an explicitly configured external target. This is the one ambiguity the
# preflight refuses to guess about.
_LOCAL_COMPOSE_HOSTS = frozenset({"postgres", "rc-postgres"})


@dataclass(frozen=True)
class MigrationTarget:
    host: str
    port: str
    database: str
    schema: str
    source: str
    from_dsn: bool
    allow_local: bool

    @property
    def is_local_compose(self) -> bool:
        """Whether the resolved host is the ambiguous local compose service."""
        return self.host in _LOCAL_COMPOSE_HOSTS


def _dsn_target(dsn: str) -> tuple[str, str, str]:
    """Extract non-secret host/port/database from a SQLAlchemy-style URL."""
    parsed = urlsplit(dsn)
    return parsed.hostname or "", str(parsed.port or 5432), parsed.path.lstrip("/")


def resolve_target(env: Mapping[str, str]) -> MigrationTarget:
    """Resolve the exact target the migration process will connect to."""
    dsn = env.get("DATABASE_URL", "").strip()
    if dsn:
        host, port, database = _dsn_target(dsn)
        source = "DATABASE_URL (credentials redacted)"
    else:
        explicit_host = env.get("POSTGRES_HOST_DOCKER", "").strip()
        host = explicit_host or env.get("POSTGRES_HOST", "").strip() or "postgres"
        port = env.get("POSTGRES_PORT", "").strip() or "5432"
        database = env.get("POSTGRES_DB", "").strip()
        source = "POSTGRES_HOST_DOCKER" if explicit_host else "POSTGRES_HOST / compose default"
    return MigrationTarget(
        host=host,
        port=port,
        database=database,
        schema=env.get("POSTGRES_SCHEMA", "").strip(),
        source=source,
        from_dsn=bool(dsn),
        allow_local=env.get("ALLOW_LOCAL_DB", "").strip() == "1",
    )


def preflight(env: Mapping[str, str]) -> int:
    """Print the resolved target and refuse an unconfirmed local-compose DB."""
    target = resolve_target(env)
    print("=== MIGRATION TARGET PREFLIGHT (no credentials are printed) ===")
    print(f"target host : {target.host or '<unset>'}")
    print(f"target port : {target.port}")
    print(f"target db   : {target.database or '<unset>'}")
    print(f"schema      : {target.schema or '<unset>'}")
    print(f"resolved via: {target.source}")
    print(f"DSN mode    : {'yes' if target.from_dsn else 'no'}")
    print(f"ALLOW_LOCAL_DB: {'1' if target.allow_local else '0'}")
    if not target.host:
        print("REFUSED: no target host could be resolved.")
        return 2
    if target.is_local_compose and not target.allow_local:
        print(
            "REFUSED: target is the local compose postgres service. "
            "Set POSTGRES_HOST_DOCKER to the external DB host, "
            "or set ALLOW_LOCAL_DB=1 to confirm the local target explicitly."
        )
        return 2
    if target.is_local_compose:
        print("CONFIRMED: local compose postgres (ALLOW_LOCAL_DB=1).")
    print("OK: target resolved; migration may proceed.")
    return 0


def main() -> int:
    """Entry point: preflight the process environment."""
    return preflight(os.environ)


if __name__ == "__main__":
    raise SystemExit(main())
