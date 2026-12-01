"""
Host-side gate for one-off Docker migration and seed containers (stdlib only).

Prints the resolved target and gate state, never a DSN, password or credential.
Every refusal exits 2 so `just` stops before any `docker compose` call. This is
the host-side counterpart of `src.scripts.migration_preflight`, which repeats
the target check inside the one-off container.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TextIO
from urllib.parse import urlsplit

REFUSED = 2

# Compose maps the local Postgres under these service names; loopback addresses
# are the disposable CI stand published on the host. Both are ambiguous: a
# wrong-DB mistake needs an explicit ALLOW_LOCAL_DB=1 confirmation.
_LOCAL_HOSTS = frozenset({"postgres", "rc-postgres", "localhost", "127.0.0.1", "::1", "host.docker.internal"})


@dataclass(frozen=True)
class Target:
    """The database a one-off container will reach."""

    host: str
    port: str
    database: str
    schema: str
    source: str
    from_dsn: bool
    allow_local: bool

    @property
    def is_local(self) -> bool:
        """Whether the host is a compose service or a host-published loopback DB."""
        host = self.host.lower()
        return host in _LOCAL_HOSTS or host.startswith("127.")


def _dsn_target(dsn: str) -> tuple[str, str, str]:
    """Extract non-secret host/port/database from a SQLAlchemy-style URL."""
    parsed = urlsplit(dsn)
    try:
        port = str(parsed.port or 5432)
    except ValueError:
        msg = "DATABASE_URL has an invalid port"
        raise ValueError(msg) from None
    return parsed.hostname or "", port, parsed.path.lstrip("/")


def resolve_target(env: Mapping[str, str]) -> Target:
    """Mirror `migration_preflight.resolve_target`: an explicit DSN wins."""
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
    return Target(
        host=host,
        port=port,
        database=database,
        schema=env.get("POSTGRES_SCHEMA", "").strip(),
        source=source,
        from_dsn=bool(dsn),
        allow_local=env.get("ALLOW_LOCAL_DB", "").strip() == "1",
    )


def validate_image_pin(env: Mapping[str, str]) -> str:
    """Require an explicit RC_BACK_IMAGE tag or digest; never accept `latest`."""
    image = env.get("RC_BACK_IMAGE", "").strip()
    if not image:
        msg = "RC_BACK_IMAGE is required: set the tested release tag or @sha256: digest"
        raise ValueError(msg)
    name = image.rsplit("/", 1)[-1]
    if "@sha256:" in name:
        if not name.split("@sha256:", 1)[1]:
            msg = "RC_BACK_IMAGE has an empty @sha256: digest"
            raise ValueError(msg)
        return image
    if ":" not in name:
        msg = "RC_BACK_IMAGE must have an explicit tag or digest (untagged images are refused)"
        raise ValueError(msg)
    tag = name.rsplit(":", 1)[1]
    if not tag or tag.lower() == "latest":
        msg = "RC_BACK_IMAGE must not be `:latest` (a cached image may be stale)"
        raise ValueError(msg)
    return image


def render(
    env: Mapping[str, str],
    stdout: TextIO,
    stderr: TextIO,
    *,
    mode: str,
    destructive: bool = False,
) -> int:
    """Print the target and return 0 only when every gate is confirmed."""
    errors: list[str] = []
    try:
        image = validate_image_pin(env)
    except ValueError as exc:
        image = "<invalid>"
        errors.append(str(exc))
    try:
        target: Target | None = resolve_target(env)
    except ValueError as exc:
        target = None
        errors.append(str(exc))

    stdout.write("=== DOCKER TARGET GATE (host side; no credentials are printed) ===\n")
    stdout.write(f"mode          : {mode}{' (destructive)' if destructive else ''}\n")
    stdout.write(f"image         : {image} (RC_BACK_IMAGE)\n")
    if target is not None:
        stdout.write(f"target host   : {target.host or '<unset>'}\n")
        stdout.write(f"target port   : {target.port}\n")
        stdout.write(f"target db     : {target.database or '<unset>'}\n")
        stdout.write(f"schema        : {target.schema or '<unset>'}\n")
        stdout.write(f"resolved via  : {target.source}\n")
        stdout.write(f"DSN mode      : {'yes' if target.from_dsn else 'no'}\n")
        stdout.write(f"ALLOW_LOCAL_DB: {'1' if target.allow_local else '0'}\n")

    if mode == "seed":
        seed_ok = env.get("ALLOW_SEED", "").strip() == "1"
        stdout.write(f"ALLOW_SEED    : {'1' if seed_ok else '0'}\n")
        if not seed_ok:
            errors.append("ALLOW_SEED=1 is required for EVERY Docker seed")
        if destructive:
            destructive_ok = env.get("ALLOW_DESTRUCTIVE_SEED", "").strip() == "1"
            stdout.write(f"ALLOW_DESTRUCTIVE_SEED: {'1' if destructive_ok else '0'}\n")
            if not destructive_ok:
                errors.append(
                    "ALLOW_DESTRUCTIVE_SEED=1 is required for a destructive seed (--reset, --renovation or seed_kppk)"
                )
    if target is not None:
        if not target.host:
            errors.append("no target host could be resolved")
        elif target.is_local and not target.allow_local:
            errors.append("local compose / host-published DB target requires ALLOW_LOCAL_DB=1")

    if errors:
        stderr.writelines(f"REFUSED: {error}\n" for error in errors)
        return REFUSED
    stdout.write("OK: gates confirmed; proceed with one pinned one-off container.\n")
    return 0


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    """CLI entry point; uses the process environment by default."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mode", choices=("migrate", "seed"))
    parser.add_argument("--destructive", action="store_true", help="Require ALLOW_DESTRUCTIVE_SEED=1 (seed only)")
    args = parser.parse_args(argv)
    if args.destructive and args.mode != "seed":
        parser.error("--destructive is only valid with the seed mode")
    return render(
        os.environ if env is None else env,
        sys.stdout,
        sys.stderr,
        mode=args.mode,
        destructive=args.destructive,
    )


if __name__ == "__main__":
    raise SystemExit(main())
