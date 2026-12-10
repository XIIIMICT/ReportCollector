# Runbook — PostgreSQL backup and restore (P1-8)

Scope: the local/standalone Compose stack (`infra/compose.db.yaml`) and the same
service as deployed in the central DWH stack. It covers **logical** backups of
the application database only; roles, tablespaces, server configuration and WAL
are out of scope.

## Scope and decision

- Local and CI PostgreSQL are disposable `postgres:19-alpine` stands. The dev
  stand uses the named volume `rc-postgres-data` mounted at
  `/var/lib/postgresql/19/docker` (`infra/compose.db.yaml`); the isolated CI
  stand owns its volume and is removed with `down --volumes`. Production is
  PostgreSQL **14** (`docs/WORKFLOW.md`, «Price audit timestamps and PostgreSQL 14»)
  on an external/central server (`docs/ARCHITECTURE.md`, «Two deployment modes»).
- **Major-version upgrade is a DATA operation, not a tag swap.** PostgreSQL 19
  cannot start on an 18 PGDATA directory: recreate the disposable volume and
  restore from a verified dump (or use `pg_upgrade`). The wave that moved the
  local/CI stands to 19 recreated only those disposable volumes and reseeded
  them; it did **not** upgrade any live or production database. The 0042/0043
  rollout gate stays an independent maintainer data decision.
- **Decision: `pg_dump` custom-format sidecar (`pgbackup`), not WAL-G /
  pgBackRest.** WAL-based tools require server-side `archive_mode` /
  `archive_command` and a separate repository; the production server is not
  configured by this repository, and no point-in-time-recovery requirement is
  recorded anywhere in the docs. At one logical database with a daily RPO, a
  verified full dump is adequate and can be delivered entirely in-repo.
  Escalation path: if a stricter RPO or PITR is requested, add WAL archiving on
  the server and a WAL-G/pgBackRest repository — do not pretend this sidecar
  provides PITR.
- Client compatibility: the sidecar image is `postgres:19-alpine`, so `pg_dump`
  19 can dump both the local/CI 19 stands and the older production 14 server.
  The reverse (a 14 client against a 19 server) is not supported and is why the
  generic `postgresql-client` image is not used. `pg_restore` can read older
  dumps, but a dump created by the 19 client is **not guaranteed to load into
  14**: never point a 19-created dump at the legacy server without an operator-
  approved compatibility test. The weekly drill restores into a scratch DB on
  the same target host as the client, so a legacy target needs a version-matched
  client; see «Still OPEN».

## Schedule, retention and RPO

| Contract | Value | Source |
|---|---|---|
| RPO (default assumption) | **≤ 24 h** — no stricter need is documented | `docs/TODO.md` (P0), this doc |
| Full backup | daily, `BACKUP_HOUR_UTC=2` (UTC) | `.env.example`, compose |
| Local retention | newest `BACKUP_RETENTION_COUNT=7` dumps in volume `rc-postgres-backups` | `infra/compose.db.yaml` |
| Restore drill | weekly, Sunday (`BACKUP_DRILL_WEEKDAY=6`) at `BACKUP_DRILL_HOUR_UTC=3` | compose |
| Off-host copy | **OPTIONAL** and off by default — see below | `BACKUP_OFFHOST_TARGET` |

Dumps are named `rc-full-<YYYYmmddTHHMMSSZ>.dump`, written as `.part` and renamed
only after `pg_restore --list` succeeds, so a truncated file is never counted or
restored. Pruning happens after the new dump is verified. A missed window (daemon
started late) is caught up on the first pass after the target hour; a run that
fails is **not** silently retried the same day — it alerts and is retried with
`just backup-now`.

`RTO` is deliberately **not** asserted here: it depends on the target host and
dump size and has not been measured.

## What the drill actually proves

`just backup-drill` restores the newest dump into a temporary database
`rc_backup_drill_<UTCstamp>` and asserts both DDL and data:

```sql
SELECT to_regclass('"<schema>".alembic_version') IS NOT NULL
   AND (SELECT count(*) FROM "<schema>".alembic_version) > 0;
```

Only if that returns `t` is the drill counted as a success; the scratch database
is dropped in a `finally` block even when the restore fails. The backup role
therefore needs `CREATEDB` (the local `postgres` superuser has it).

## Restore procedure

1. Announce a maintenance window and stop the application workers so no writes
   land during the restore. Keep the original dump and the original database
   until the restored copy has been verified.
2. List the dumps (the sidecar's own volume is the source of truth):

   ```sh
   docker compose run --rm --no-deps --entrypoint sh pgbackup \
     -c 'ls -lh /var/backups/reportcollector'
   ```

3. Rehearse first on a disposable stand with `just backup-drill`; it performs
   the exact restore + assertion + cleanup sequence below against the newest
   dump.
4. For a real recovery create a target database (example name `rc_restore`) and
   restore into it with the same tools the sidecar uses:

   ```sh
   docker compose run --rm --entrypoint sh pgbackup -c \
     'PGPASSWORD="$POSTGRES_PASSWORD" createdb -h "$POSTGRES_HOST" -p "$POSTGRES_PORT" -U "$POSTGRES_USER" rc_restore && \
      PGPASSWORD="$POSTGRES_PASSWORD" pg_restore --no-owner --no-privileges --exit-on-error \
        -h "$POSTGRES_HOST" -p "$POSTGRES_PORT" -U "$POSTGRES_USER" -d rc_restore \
        /var/backups/reportcollector/<dump-file>'
   ```

5. Run the assertion from the previous section against `rc_restore` (with
   `psql -v ON_ERROR_STOP=1`) and check a few known business row counts.
6. Point the application at the restored database (`POSTGRES_HOST` /
   `POSTGRES_DB`, same `POSTGRES_SCHEMA`), start the workers and verify
   `GET /health`, `GET /ready` and one save/undo smoke test. Run `just migrate`
   only if the dump predates the current migration head; applied migrations are
   immutable (`docs/WORKFLOW.md`).

Never restore over the live database in place: restore to a new database,
verify, then switch the connection.

## Containerized migration (one-off prod image)

Operator path for schema changes: no `uv`/dev venv on the host (the host-side
gate is stdlib-only). The `prod` image carries `migrations/` and `alembic.ini`
(no separate `migrate` target or image to pull), so the one-off container is
**a freshly built image from the current tree**. `just migrate` stays as the
legacy developer path. Seeds use the same path — see «Containerized seeds» below.

Both migration and seed recipes run through `infra/compose.migrate.yaml`, a
one-off override that adds `extra_hosts: host.docker.internal:host-gateway`
only. There is no image version parameter: each recipe builds the `prod` target
immediately before starting the one-off container, so the newest available
source is always used.

### Target and gate check

The host-side
`python -m src.scripts.check_docker_target migrate|seed [--destructive]` gate
prints the resolved target and gate state without ever printing a password or
DSN. Every refusal exits `2`, so `just` stops before any image build or
container starts.

Deployment publishes a tested image archive tagged with the release SHA; images
are not rebuilt after tests (`docs/WORKFLOW.md`). Identify the digest actually
deployed and use that exact tag/digest for the migration container:

```sh
docker inspect --format '{{.Image}}' rc-back          # image id used by the running app
docker image inspect --format '{{json .RepoDigests}}' <image-id>
# Load/use the tested archive for that SHA; do NOT build from a different commit.
# Confirm compose's `back` image is the pinned one (docker compose --profile prod images);
# `docker compose run` builds only when the image is missing — never pass --build here.
```

### Target contract (preflight)

Secrets stay in the root `.env` (`env_file` in `compose.yaml`); no new secret
store and no GitHub Secrets for the production DB. For an external DB set
`POSTGRES_HOST_DOCKER` to its address in `.env` (compose maps it to
`POSTGRES_HOST` inside the container). On a deliberate local compose target,
set `ALLOW_LOCAL_DB=1` explicitly.

`python -m src.scripts.migration_preflight` prints **host / port / database /
schema / resolution source** and never a password or full DSN. It exits `2`
and refuses to continue when the target is still the local compose `postgres`
service and `ALLOW_LOCAL_DB != 1`. Both checks agree: the host-side gate also
treats loopback / `host.docker.internal` targets as local. `just` stops on any
non-zero exit, so the upgrade never starts. The recipes pass the resolved
`POSTGRES_*`, `LOGISTICS_DICT_SCHEMA` and `ALLOW_LOCAL_DB` values into the
one-off container with `-e VAR` (no values on the command line).

`--no-deps` is mandatory for the one-off `back` container: `front` has
`depends_on: back`, and a plain `run` would start/recreate unrelated services.
The app workers themselves are **not** stopped by this command — that is the
maintenance-window step below.

### Exact commands (maintenance window)

1. Announce the window, stop/scale down all app workers, confirm no import job
   is pending, and take + verify a fresh dump before any schema change
   (`just backup-now`, `just backup-drill`; `docs/RUNBOOKS.md` above).
2. The recipes rebuild the prod image from the current tree. All commands
   below run from the repo root.

   ```sh
   just migrate-docker-current          # preflight + alembic current (read-only)
   docker compose --profile prod run --rm --no-deps back \
     python -m src.scripts.audit_plan_work_code_duplicates --format json
   # equivalent explicit form, when overriding the target for one command:
   docker compose -f compose.yaml -f infra/compose.migrate.yaml --profile prod \
     run --rm --no-deps -e POSTGRES_HOST_DOCKER=<prod-db-host> -e POSTGRES_PORT=5432 \
     back python -m src.scripts.migration_preflight
   ```

3. Apply and verify (the tool always runs to `head`):

   ```sh
   just migrate-docker                  # preflight, then python -m migrations.upgrade
   just migrate-docker-current          # assert the expected revision
   docker compose --profile prod up -d --no-build back front
   ```

Step 2's audit is the read-only gate for 0042/0043; step 3 does not clean data
or delete rows. Restart workers only after the version check.

### Timeouts and concurrency

The connection sets `lock_timeout=30s` (hard-coded in both
`migrations/upgrade.py` and `migrations/env.py`; `DATABASE_LOCK_TIMEOUT_MS` in
`.env` does not change it) and inherits `statement_timeout=60000`. A blocked
migration **fails loudly** after 30 s rather than queueing — keep workers
stopped during the window. Heavy table rebuilds (0041) also need free disk and
WAL headroom (`docs/WORKFLOW.md`). One migrator at a time: a second runner
waits on the `alembic_version` lock and then fails on the same timeout.

### 0042 / 0043 gate — read-only audit, no automatic cleanup

Migration 0042 creates `uq_r_plan_rows_plan_work_or_repair_code` with a plain
`CREATE UNIQUE INDEX` (no `IF NOT EXISTS`); it fails on any duplicate. 0043 is
a linear child and inherits the gate. There is **no stop-at-0041 option**: the
wrapper calls `command.upgrade(config, "head")`, so a live rollout with
duplicates present fails, with the transaction rolled back.

The published audit (`src.scripts.audit_plan_work_code_duplicates`) runs
`SELECT`-only under `SET TRANSACTION READ ONLY`, exits non-zero when duplicates
exist, and `--dry-run` merely prints a commented SQL template. It never picks
a surviving row and never deletes, updates or seeds anything. Duplicate
cleanup is a reviewed maintainer data change; this tool and this change do not
perform it. Exact status and procedure — `docs/DATA-JOBS.md`,
«Work-code uniqueness rollout» / «Plan work-code revision rollout».

### Rollback

Preferred rollback is the backup path from «Restore procedure»: restore the
verified pre-migration dump into a **new** database, verify, switch the app
connection, and redeploy the previous image digest. Do not restore in place.
Do not run baseline downgrade on a populated database (it drops application
tables). Targeted downgrades exist — 0042 drops only the index, 0043 drops the
triggers/function/column (`docs/DATA-JOBS.md`) — but they are operator
decisions, not part of this runbook's automatic behavior.

### CI smoke (disposable stand only)

`.github/workflows/nightly.yaml` has a `Nightly Docker migration smoke` job:
it builds the `prod` image, creates two throwaway schemas in the disposable CI
Postgres, seeds the dict fixture into the throwaway dict schema, runs the same
preflight + `python -m migrations.upgrade` to `head`, asserts
`alembic current` is `0056_delivery_timestamp_defaults` (verified `alembic heads`), and drops both schemas in
a `finally`/`trap`. The local target is explicitly confirmed with
`ALLOW_LOCAL_DB=1` **because it is the disposable CI compose postgres**. It
never touches the shared `rc` schema, any persistent database or a
non-disposable environment, and it is not a required PR gate (branch protection
still requires only `CI required` from `ci.yaml`). The separate
`Nightly Docker seed smoke` job exercises the same one-off path for seeds — see
«Containerized seeds» below.

## Containerized seeds (freshly built image, explicit gates)

The Docker seed recipes use exactly the migration contract: the host-side
`check_docker_target` gate runs first, then the recipe builds the prod image
from the current tree and the one-off container repeats `migration_preflight`
before the seeder. Everything runs with `--no-deps`; there is no image version
parameter. All seed recipes are `@`-prefixed;
optional secrets are passed with `-e VAR` (no `=value`), so neither `just` nor
the captured log prints a password. No `uv`/dev venv is needed on the host for
the seed itself (the gate is stdlib-only).

### Gates — required before every recipe

```dotenv
ALLOW_SEED=1                       # EVERY seed, including the read-only -current recipe
ALLOW_LOCAL_DB=1                   # ONLY for a local compose / host-published disposable DB
ALLOW_DESTRUCTIVE_SEED=1            # ONLY for the three destructive recipes below
KEYCLOAK_ENABLED=false             # when RC_SEED_E2E_FIXTURES=1 on an isolated stand
RC_SEED_E2E_FIXTURES=1             # optional: four reserved local-auth users + demo codes
E2E_TEST_PASSWORD=<per-stand value> # optional: >=8 chars, one source for seed and Playwright
```

The host gate refuses with exit `2` (and no container/DB contact) when
`ALLOW_SEED` is unset, when a destructive recipe lacks
`ALLOW_DESTRUCTIVE_SEED`, or when a local/host-published target lacks
`ALLOW_LOCAL_DB=1`. Set
`POSTGRES_HOST_DOCKER` for an external DB; `host.docker.internal` reaches a DB
published on the Docker host (the override supplies `host-gateway`).

### Safe / idempotent recipes

```sh
just seed-docker-current      # READ-ONLY: migration_preflight + alembic current + seed_presence counts
just seed-docker-dev-dict     # local/CI fixture: corporate DDL + fixed-UUID demo rows
just migrate-docker           # schema must exist before a data-only seed (0035/0046 need `dict`)
just seed-docker-data         # seed_database --data-only: natural-key matched rows, no DDL
just seed-docker              # seed_database (no flags): create_all + enum, idempotent, no DROP/TRUNCATE
just seed-docker-logistics    # idempotent: logistics project, hazard classes 1..9, admin link
just seed-docker-mappings     # idempotent: mappings project + admin link (no `dict` writes)
just seed-docker-current      # verify revision and row counts again
```

On a fresh disposable dev or CI stand run `seed-docker-dev-dict` before
`migrate-docker`, then load application data. The seed loads the full 32-table
fixture from `back/src/external_dict/schema.sql`, followed by fixed-UUID demo
rows. It supports distinct logistics and mappings dictionary schemas. It
preserves existing nonempty dictionary schemas and only fills an absent or empty
raw exchange-rate source. Use a fresh isolated schema or explicitly recreate an
obsolete local fixture before seeding. The production external schema belongs
to its operator and is read-only to ReportCollector.

`seed-docker-data` creates the five projects, assets/raw-material links,
two movement periods, price rows, users and the small renovation plan; re-runs
reuse rows by natural key. `seed-docker` adds `CREATE TABLE IF NOT EXISTS` +
the price-kind enum and is safe to repeat; it deliberately **never** reaches
`DROP SCHEMA` or `TRUNCATE`. `seed-docker-logistics` and `seed-docker-mappings`
create only our own-side rows (they never read or write the external `dict`
schema); `seed-docker-data`
already calls `seed_mappings()` too, so the standalone mappings recipe is only
needed for a targeted setup. A second run of any of these must leave the
presence counts unchanged — that is the idempotency
check documented in `docs/TODO.md`.

### Destructive recipes — separate and hard-gated

```sh
just seed-docker-renovation   # seed_database --renovation: TRUNCATE r_plan_rows, r_plans, r_reference_values RESTART IDENTITY CASCADE
just seed-docker-kppk         # seed_kppk: TRUNCATE/rebuild KPPK-owned copies, org_products, period/cost rows
just seed-docker-reset        # seed_database --reset: DROP SCHEMA IF EXISTS "<schema>" CASCADE -- DISPOSABLE ONLY
```

Each requires **both** `ALLOW_SEED=1` and `ALLOW_DESTRUCTIVE_SEED=1`, plus
`ALLOW_LOCAL_DB=1` for a local target. `--renovation` preserves `app_users`
and `projects` but user edits in those three tables are unrecoverable.
`seed_kppk` rebuilds its tables in one transaction and aborts with no writes on
an unresolved dictionary; manual KPPK edits are discarded. `--reset` reaches
`DROP SCHEMA ... CASCADE` (`back/src/scripts/seed_database.py:983-984`) and is
**never** exposed through a safe recipe. Never point any destructive recipe at
production or a shared/persistent DB.

### Dependencies, gates and scope

- **0042 / 0043:** the migration wrapper always goes to `head`; 0042 uses a
  plain `CREATE UNIQUE INDEX` and fails on duplicates, 0043 is a linear child.
  A seed is **not** a cleanup path for that gate: run the read-only audit
  (`audit_plan_work_code_duplicates`) from a freshly built image and leave
  duplicate cleanup to a reviewed maintainer data change. No live rollout and
  no automatic row deletion is performed by these recipes.
- **Valkey:** the seeders open no Valkey client; a one-off `--no-deps` container
  does not need it. The app stack does (default `redis://valkey:6379/0`), and
  e2e needs a running stand.
- **Keycloak:** `RC_SEED_E2E_FIXTURES=1` requires `KEYCLOAK_ENABLED=false`;
  `AUTH_SEED_ADMIN_*` must be set as a pair and overwrites seeded admin hashes —
  use neither on a non-disposable stand.
- **CI smoke:** `.github/workflows/nightly.yaml` has `Nightly Docker seed smoke`:
  it builds the `prod` image, creates throwaway app + dict schemas on the
  disposable CI Postgres, runs the pinned `seed-docker-dev-dict` →
  `migrate-docker` → `seed-docker-data` → `seed-docker-current` chain (twice for
  the idempotent steps), then drops the scratch schemas. It proves the gate
  negatives (missing `ALLOW_SEED` / `ALLOW_DESTRUCTIVE_SEED` / pin → exit 2, no
  container contact) and never touches the shared `rc` schema, a persistent
  database, a live 0042/0043 rollout or a production image.

## Drill cadence and trigger

- Automatic: weekly as in the table above.
- Manual: `just backup-drill` after any change to the backup sidecar, the
  restore procedure, the `POSTGRES_SCHEMA` value or a PostgreSQL major upgrade,
  and before a maintenance window that depends on a rollback.

## Off-host copy (OPEN by default)

`BACKUP_OFFHOST_TARGET` is optional. It must be a whitespace-separated command
containing exactly one `{file}` token; the sidecar substitutes the absolute dump
path and runs it **without a shell** (`shlex.split` + `subprocess.run(shell=False)`):

```dotenv
BACKUP_OFFHOST_TARGET=aws s3 cp {file} s3://my-bucket/reportcollector/pg/
BACKUP_OFFHOST_TARGET=rsync -a {file} backup-host:/srv/reportcollector/pg/
```

Credentials come from the operator's environment, an IAM role or an ssh agent —
**no credential is stored in this repository** and no S3/MinIO/rsync
infrastructure is created by this change. When the variable is empty (the
default), the off-host copy is skipped entirely, `pg_backup_offhost_configured`
is `0` and **the off-host requirement is NOT satisfied**. There is no alert that
claims it is satisfied; the operator must configure and verify a destination.
The local restore drill does not exercise any off-host target.

## Monitoring contract

The sidecar exposes a narrow stdlib Prometheus endpoint on `pgbackup:9113`
(no host publication). Prometheus scrapes it as job
`reportcollector-pg-backup` (`infra/prometheus/prometheus.yml.tpl`). The
central DWH stack must add the same scrape job against its own backup service
and copy `alert-rules.yml` into its `rules/` directory, exactly as it already
does for the other ReportCollector rules (`docs/ARCHITECTURE.md`,
"Two deployment modes").

| Metric | Type / labels | Meaning |
|---|---|---|
| `pg_backup_last_success_age_seconds` | gauge | seconds since last verified dump, computed at scrape time |
| `pg_backup_last_failure_timestamp_seconds` | gauge `{operation="dump\|verify\|offhost\|prune\|drill"}` | last failure per operation |
| `pg_backup_runs_total` | counter `{outcome="success\|failure"}` | backup runs |
| `pg_backup_last_duration_seconds` | gauge `{operation=…}` | last operation duration |
| `pg_backup_last_size_bytes` | gauge | newest dump size |
| `pg_backup_files_retained` | gauge | dumps kept locally |
| `pg_backup_offhost_configured` | gauge | `1` when a target is configured, `0` otherwise |
| `pg_backup_drill_last_success_age_seconds` | gauge | seconds since last successful drill |
| `pg_backup_drill_last_failure_age_seconds` | gauge | seconds since last failed drill (1-year sentinel if never) |
| `pg_backup_drill_runs_total` | counter `{outcome="success\|failure"}` | drills |

All series additionally carry the scrape labels `job=reportcollector-pg-backup`
and `env=<LOG_ENV>`. Alerts (group `reportcollector_pg_backup` in
`infra/prometheus/alert-rules.yml`):

| Alert | Condition | Severity |
|---|---|---|
| `PgBackupExporterDown` | `up{job="reportcollector-pg-backup"} == 0` for 10m | warning |
| `PgBackupFailed` | any failure counter increase in 6h | warning |
| `PgBackupOverdue` | last success age > 90 000 s (25 h) | critical |
| `PgRestoreDrillFailed` | last drill failure age < 24 h | warning |
| `PgRestoreDrillOverdue` | last successful drill age > 691 200 s (8 d) | warning |

The provisioned dashboard **ReportCollector · Сервис**
(`infra/grafana/provisioning/dashboards-json/service.json`, panels 16–17) shows
backup age/size/retention and drill age. Edit the JSON, not the browser
(`allowUiUpdates: false`).

## Alert response

| Alert | First action | Escalation |
|---|---|---|
| `PgBackupExporterDown` | `docker compose ps pgbackup`, `just backup-logs`; check `net` and the healthcheck | recreate the sidecar; verify the scrape target in Prometheus |
| `PgBackupFailed` | read `pg_backup_last_failure_timestamp_seconds{operation=…}` and the sidecar log for the failing tool/rc | fix DB connectivity/disk/off-host command, then `just backup-now` |
| `PgBackupOverdue` | treat as RPO breach: `just backup-now`, confirm `pg_backup_files_retained` grows | notify the operator; schedule a manual drill and record the gap |
| `PgRestoreDrillFailed` | run `just backup-drill` and read the `pg_restore`/assertion error | a dump may be unrestorable: do not rely on it; verify an older dump and escalate |
| `PgRestoreDrillOverdue` | confirm the weekly window and `CREATEDB` rights, then `just backup-drill` | if the role cannot create scratch DBs, grant `CREATEDB` to the backup role |

## Exit codes

`0` — success. `1` — backup/drill failure without a tool code (no dump,
assertion failed, scratch cleanup failed). `2` — configuration error (bad
identifier, missing `{file}` token, bad integer range). Any other non-zero
value is the failing `pg_dump` / `pg_restore` / `psql` / `createdb` / `dropdb` /
off-host command's own return code. One-shot modes (`just backup-now`,
`just backup-drill`) propagate it to the caller; the daemon records the same
information in the metrics above instead of exiting.

## Still OPEN

- Off-host destination: none configured and none exercised here
  (`BACKUP_OFFHOST_TARGET` is empty by default). No target was contacted.
- RTO and any stricter RPO need an operator decision; 24 h is an assumption.
- PITR/WAL archiving is not implemented (see the decision above).
- The central DWH stack's scrape/rule wiring is an operator action, as for the
  existing alert rules; it was not exercised in this repository.
- Alert delivery to the operator mailbox was not re-verified here (last
  explicit check noted in `docs/TODO.md`).
- PostgreSQL 19 was applied ONLY to the disposable local/CI stands. The
  production 14 server, any 19→14 dump compatibility and a live major upgrade
  are operator gates; no live rollout is claimed here.
