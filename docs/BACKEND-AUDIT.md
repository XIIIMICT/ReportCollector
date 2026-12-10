# Backend audit & remediation guide — ReportCollector

Status: audit performed 2026-12-05 on `dev` (commit `ee67561`) by a dedicated
audit pass. Environment: Python 3.15.0, FastAPI 0.165.0, Starlette 1.10.0,
SQLAlchemy 2.1.9 / SQLModel 0.0.50, asyncpg 0.32.0, valkey-py 6.2.0, granian
2.8.9, PostgreSQL 19 (local/CI stands; prod still on 14 — owner gate, see
`docs/TODO.md`). Full suite measured locally: **889 passed / 17 skipped in
510 s** (`uv run --directory back pytest -q`, both stores' fixtures on the
memory backend).

Review outstanding findings against current code before implementation. Follow
`docs/WORKFLOW.md` for branch and verification requirements.

## 1. Core / HTTP layer

### B-CORE-2 (P2) — The auth rate-limit middleware is the only BaseHTTPMiddleware-style middleware left

**Evidence.** `back/src/main.py:125` (`@app.middleware("http")`).
`ImportUploadLimitsMiddleware` (`src/common/upload_limits.py`) and
`RequestMetricsMiddleware` (`src/observability.py`) are already pure-ASGI
wrappers — the codebase's own idiom.

**Why it matters.** Starlette's `BaseHTTPMiddleware` (which
`@app.middleware("http")` produces) runs the downstream app in a separate
anyio task with memory-object-stream copying per request; it measurably costs
throughput (documented 1.7–4x in pathological proxies; ~30 % overhead
reduction reported after converting to pure ASGI) and it materializes response
body streams in a way the codebase elsewhere deliberately avoids. Every HTTP
request to `/api/*` pays it, including large exports streamed through.

**Fix.** Rewrite `rate_limit_auth` as a pure-ASGI middleware class (same
pattern as `ImportUploadLimitsMiddleware`: inspect `scope["path"]`, short-
circuit for non-auth paths, wrap nothing otherwise). Keep the metric labels
and the 429 body byte-identical so tests pass unchanged. Reference shapes:
`src/common/upload_limits.py:26-63`.

**Guard.** `tests/test_rate_limit.py` (all cases), plus
`tests/test_metrics.py::test_health_is_measured_even_though_it_is_not_logged`
must stay green without edits.

### B-CORE-3 (P2) — Rate-limit degradation is fail-open and invisible

**Evidence.** `back/src/main.py:134-146`: on `ValkeyError`/`TimeoutError`
(within a 0.5 s budget) the request is **allowed** and only
`AUTH_RATE_LIMIT_EVENTS{storage="fallback",outcome="degraded"}` increments.
The metric appears in zero alerts (§5 table) and only in a dashboard panel if
at all.

**Why it matters.** A Valkey outage silently disables login throttling for as
long as it lasts; the in-memory fallback dict (`_rate_limit_store`) does NOT
take over when the Valkey check fails — it only runs after `fallback=True`
sets `allowed=True`, then caps via the local window (so it does rate-limit
per-process after the first failure; correct the record: the fallback IS
enforced locally — but per-process only, and only once degraded). The
detection gap is real: nothing alerts on `degraded`.

**Fix.** Add one alert rule: `increase(auth_rate_limit_events_total{outcome="degraded"}[5m]) > 0`
→ warning («Ограничитель входа перешёл на локальный режим»), and one panel in
`infra/grafana/provisioning/dashboards-json/service.json`. Both files already
have promtool tests (`infra/prometheus/alert-rules.test.yml`) — extend them.

## 2. Collaboration (`collab/ws.py`, `store.py`, `undo.py`, `access.py`, `journal.py`, `outbox.py`)

### B-COLLAB-2 (P2) — `lease:renew` is per-cell round trips; acquire/release were batched

**Evidence.** `src/collab/ws.py:872-875`: `for cell_key in cells: await
store.renew_lease(...)` — one EVALSHA per cell. Acquire and release were
batched into single EVALSHA scripts in P1-2 (`docs/LEASE-BATCHING.md`; the doc
explicitly notes «lease:renew and disconnect cleanup stay per-cell» — a
recorded scope cut, not an oversight to silently redo).

**Why it matters.** The client renews all owned leases every 10 s
(`front/src/shared/collab/ws-client.ts:449`). A user holding the documented
maximum of 500 cells generates 500 sequential Valkey round trips per renewal
per socket, serialized on the event loop, on top of the per-message access
recheck (`_handle_message` opens a session, takes the shared project advisory
lock, resolves access, and takes row locks for lease messages —
`ws.py:764-783`). At the 50-user target with wide selections this is a
constant background load amplified by the number of leased cells.

**Fix.** Mirror `_BATCH_RELEASE_LEASE_SCRIPT`: a Lua script that renews every
key whose GET equals the owner payload and returns one 0/1 verdict per cell
(`store.renew_leases(keys, owner) -> list[bool]`), called once per
`lease:renew` message. Keep per-cell semantics: a cell whose owner changed is
silently not renewed (current behavior — `renew_lease` returns False and the
client's next TTL expiry surfaces it). Update `docs/LEASE-BATCHING.md` with
the renewed measurement (k=500 before/after).
**Owner-decision note:** this revises a recorded scope cut — flag it in the
branch body, it is a mechanical extension of the approved design, not a
protocol change.
**Guard.** Extend `tests/test_lease_batching.py` and the Valkey-mode contract
test (`tests/test_valkey.py`) with renew batches; existing per-cell tests stay
green.

### B-COLLAB-3 (P2) — Undo/redo replay is N+1 over the store

**Evidence.** `src/collab/undo.py::_switch_entry`:
- conflict scan `for cell in cells: _check_conflict(...)` (`undo.py:238-242`)
  → per cell `store.get_cell_state` (1 query) + `store.get_lease` (1 query),
  sequential (`undo.py:351-383`);
- apply loop `for cell in cells: revision = await store.bump_cell_state(...)`
  (`undo.py:311-316`) — one PG upsert per cell, while the PATCH path uses the
  batched `JournalStore.bump_cell_states` (`persistence.py:144-164`).

**Why it matters.** A 500-cell undo (the batch limit; renovation retains a
500-cell limit, raw-materials allows 10 000) performs ~1 500 sequential
round trips before applying anything, all inside the request transaction
while holding the shared project gate and row locks. `JournalStore` already
proves the batched shape (`bump_cell_states`); `ValkeyStore.get_leases`
(`store.py:317-320`) is a ready batch primitive that `_check_conflict`
ignores.

**Fix.**
1. Add `JournalStore.get_cell_states(keys)` (single `SELECT ... WHERE key =
   ANY(...)` against `collab_cell_states`, same JSONB shape) and use
   `store.get_leases(...)` once; keep verdicts per cell.
2. Replace the per-cell `bump_cell_state` with the existing batched
   `bump_cell_states` and map results back onto `AppliedCell.revision`.
3. Guard: `tests/test_plan_row_undo.py`, `tests/test_undo_rights.py` and
   `tests/test_collab.py::test_undo_batch_restores_all_cells` must stay green;
   add an assertion that a 200-cell undo issues a bounded number of store
   calls (monkeypatch counting, mirroring `test_import_bounded_memory.py`'s
   style).

### B-COLLAB-4 (P2) — Cell-change fan-out and outbox dispatch are per-row round trips

**Evidence.**
- `src/collab/events.py:44-60`: `publish_cell_changed` awaits
  `store.publish(...)` **per cell** — a 500-cell PATCH produces 500 sequential
  Valkey PUBLISH commands (plus 500 `collab_outbox` rows committed with the
  edit, which is fine).
- `src/collab/outbox.py:30-33`: `dispatch_once` loops `for event in events:
  await store.publish(...); await session.delete(event)` — up to 256
  sequential PUBLISH + delete pairs per 50 ms cycle. Raw-materials batch edits
  accept up to 10 000 cells (`docs/COLLAB.md`), so one large batch inserts
  10 000 outbox rows that the dispatcher then drains row-by-row.

**Why it matters.** This is on the latency path other clients perceive
(«cell:changed» arrives only after the outbox cycle). Nothing is measured
today (`docs/LOAD-BASELINE.md` lists notification latency UNMEASURED), but the
shape is a 100x pipeline opportunity with no semantic change: at-least-once,
per-room ordering among committed records is preserved if a batch is
published in id order through one pipeline.

**Fix.**
1. `ValkeyStore.publish_many(room, messages)` using one
   `pipeline(transaction=False)` of PUBLISH commands (pub/sub ordering is
   guaranteed per connection); `MemoryStore` mirrors it.
2. `dispatch_once` batches the whole page into one `publish_many` call, then
   deletes in one statement (`DELETE ... WHERE id = ANY(...)`).
3. Guard: `tests/test_backend_guarantees.py::test_outbox_worker_retries_and_prunes_expired_history`
   and `test_outbox_retries_without_losing_committed_data` stay green; add a
   bounded-calls assertion as in B-COLLAB-3.
4. While there: add the outbox depth/oldest-event metrics the TODO already
   requests (`data_operation_duration_seconds`-style gauges fed by
   `dispatch_once`) — §5.

### B-COLLAB-5 (P3) — Disconnect cleanup releases leases one-by-one

**Evidence.** `src/collab/ws.py:900-903`: `for cell_key in list(owned_leases):
await store.release_lease(...); await store.publish(...)` — 2 sequential
round trips per leased cell on every socket close. The batched
`release_leases` (`store.py:297-303`) already returns per-cell verdicts; the
publishes for released cells can be collected and sent as one pipeline (or one
`publish_many` after B-COLLAB-4).

**Fix.** Batch with `release_leases`, then `publish_many` the
`cell:unlocked` events for released cells. Guard: `tests/test_collab.py`
disconnect cases (`test_ws_project_isolation`, lease cleanup tests).

### B-COLLAB-7 (P3) — Dead Valkey-side undo/cell-state API retained next to the PostgreSQL journal

**Evidence.** Production code paths use `JournalStore` (PostgreSQL) for
history and cell states. The Valkey/Memory implementations of the same API
have **no production callers** (verified by grep): `ValkeyStore.push_actions /
next_action / undo_state / list_actions / mark_action_undone / clear_redo /
clear_undo_stack / clear_undo_state_for_scope / clear_cell_states_for_table /
bump_cell_state / get_cell_state / next_action_id / acquire_lease` and the key
builders `undo_stack_key / cell_state_key / action_seq_key`, constants
`UNDO_SCAN_LIMIT / RATE_LIMIT_MAX_KEYS` (`store.py:36-61`, 268-427), plus the
mirrored `MemoryStore` methods. `docs/COLLAB.md` says the old journal API is
«retained only for transport compatibility tests». `JournalStore.__getattr__`
(`persistence.py:24-25`) silently forwards anything it does not define to the
Valkey store — so the dead surface is one `store.` call away from being
"used" again by accident.

**Fix.** Delete the dead methods + key builders + their store-contract
duplication; narrow `JournalStore.__getattr__` to an explicit allowlist of
forwarded names (leases/presence/rate-limit/publish primitives) or remove
delegation entirely by composing. Keep `tests/test_valkey.py` /
`tests/test_store_contract.py` only for the surviving surface. This matches
the recorded intent («retire the legacy in-memory/transport APIs») — see
B-JOBS-1 for the export twin. ~250 lines removed.

## 3. Durable jobs (`common/job_*`, `durable_*`, `export_jobs`, `query_exports`)

### B-JOBS-3 (P3) — Admission/claim bookkeeping loads unbounded sets into Python

**Evidence.** `src/common/job_repository.py:58-67` (`create`) selects **all**
active job owner ids and counts in Python; `claim` (`:89-153`) is fine
(bounded, `with_for_update`). Data volume: ≤8 active jobs by contract — the
Python count is harmless today. Record-only: if `MAX_ACTIVE_JOBS` ever grows,
replace the owner list with `SELECT count(*), count(*) FILTER (WHERE
user_id = :u) GROUP BY NULL`. No action needed now; noted to prevent a future
"why is this loading the table" regression.

---

## 4. XLSX pipeline (`common/xlsx_stream.py`, `xlsx_table.py`)

No correctness findings. The streaming writer, append-only container rules
(data descriptors, no zip64, 4 GiB ceiling) and merge/row-order defenses are
well-tested and documented (`docs/DATA-JOBS.md` «Exported workbook layout»,
landmine 9 in `back/AGENTS.md`). Two micro-observations, both P3 and
**optional**:

- **B-XLSX-1.** `TableWorkbookWriter.write_rows` calls
  `self._sheet.write(...)` once per row (`xlsx_table.py:383-395`); joining the
  batch into one write per `write_rows` call reduces zlib-feed syscalls for
  the 306k-row plan. Only worth it with a measured export-wall regression;
  the Phase measurements show the writer is not the bottleneck.
- **B-XLSX-2.** `_column_styles` re-parses `STYLES_XML` with ElementTree per
  writer instantiation (`xlsx_table.py:53-83`). Cache the derived stylesheet
  keyed by the alignment variants if profiling ever shows it.

---

## 5. Observability (metrics, logging, alerts, dashboards)

### B-OBS-1 (P2) — Metric coverage gaps

Cross-check of the 50 metric names emitted by `src/metrics.py` against
`infra/grafana/provisioning/dashboards-json/*.json` and
`infra/prometheus/alert-rules.yml`:

| Metric | Dashboard | Alert | Note |
|---|---|---|---|
| `db_connection_checkouts_total` | — | — | pair with `db_pool_acquire_seconds` |
| `db_connection_hold_seconds` | — | — | **the** long-transaction signal (imports hold ~60 s); p95 panel |
| `db_connection_invalidations_total` | — | — | spike = DB restart/network |
| `db_pool_size` | — | — | capacity changed silently |
| `db_queries_total` / `db_query_errors_total` | — | — | QPS baseline |
| `export_job_oldest_seconds` | — | — | TODO already requests oldest-job alerting |
| `export_jobs_completed_total` | — | — | trend only |
| `export_jobs_rejected_total` | — | — | admission rejections (429s) invisible |
| `http_request_upload_bytes` / `http_response_bytes` | — | — | size profile |
| `http_response_failures_total` | — | — | interrupted responses (covered indirectly via `http_last_failure`) |
| `import_rejections_total` / `import_upload_bytes` | — | — | import abuse/size profile |
| `cache_hits_total` / `cache_misses_total` | — | — | read-cache effectiveness |
| `auth_rate_limit_events_total{degraded}` | — | — | see B-CORE-3 |
| `runtime_disk_size_bytes` | — | — | free% needs total |

`docs/TODO.md` already owns the queue/outbox metric gap; the table above is
the **rest** of the gap. Fix in one change: add the five highest-value panels
(`db_connection_hold_seconds` p95, `export_jobs_rejected_total` rate,
`import_rejections_total`, `export_job_oldest_seconds`, degraded limiter) and
two alerts (`export_jobs_rejected_total > 0` in 15 m as warning; degraded
limiter from B-CORE-3). Extend `alert-rules.test.yml`. Keep the shared
monitoring contract: a new dashboard or metric must be documented in the same
change (`docs/ARCHITECTURE.md` «Monitoring»).

### B-OBS-3 (P3, recorded) — Child-process metrics stay outside the registry

Already documented (`docs/RENOVATION-DESIGN.md`: «Child-process DB/RSS/CPU
metrics currently do not join the API registry») and owned by TODO
(«Aggregate metrics correctly across API workers and child processes»). Not
re-litigated here; listed so the fixing agent does not double-track it.

---

## 6. Tests & suite performance

Measured baseline (memory backend, Windows dev machine, `pytest -q
--durations=150`): **510 s wall, 507 s summed test time, 906 items (889
passed / 17 skipped)**. CI additionally runs the whole suite a second time for
the Valkey matrix (`ci.yaml` job `back`, 15-minute timeout per leg) — so suite
time is paid twice on every PR.

### B-TEST-1 (P1) — 71 % of suite time is per-test schema rebuilds

**Evidence.** JUnit aggregation: tests ≥2 s = 81 items = **358 s (71 %)**.
Breakdown: 56 tests in the 3–4 s bucket, 17 in 4–6 s, 5 over 6 s. The
3–4.5 s items are almost all `setup` phases of `real_schema` /
`migration_schema` tests: each drops and recreates `TEST_SCHEMA` /
`MIGRATION_SCHEMA` and runs `alembic upgrade head` from scratch
(`tests/conftest.py:624-654`), then re-seeds via `_seed_session`. Top files by
total: `test_migrations` 79 s/22, `test_durable_imports` 57 s/15,
`test_durable_exports` 47 s/13, `test_existing_code_oracle` 47 s/6,
`test_preflight_plan_snapshot` 34 s/10, `test_backend_guarantees` 24 s/20.
The default `db_session` path (one schema per session, rollback per test,
`conftest.py:336-360`) is already optimized and is the model to extend.

**Fix (choose one, ask owner — §11).**
1. **Template-restore (recommended).** After the session's first migration,
   dump the migrated+seeded schema once (`pg_dump --schema-only` plus the
   fixture data rows, or `CREATE DATABASE rc_test_template TEMPLATE ...` with
   a separate throwaway DB) and restore it per `real_schema` test instead of
   replaying alembic. A schema-only restore is typically <1 s. Keep the
   alembic path for `test_migrations.py` (it exercises the chain by design —
   22 tests ≈ 79 s stays, the rest converts).
2. **Keep-on-failure isolation.** Only rebuild when a `real_schema` test
   actually mutated shared state; group `real_schema` tests to reuse one
   schema with TRUNCATE between them (the fixture already keeps `_TEST_DICT_TABLES`).
3. Minimum viable: mark `real_schema`/`migration_schema` tests
   `@pytest.mark.slow`, run them in the nightly matrix (already exists:
   `nightly.yaml`) and keep a fast PR subset — **only with owner approval**,
   since CI required gates currently include them.

**Guard.** Suite wall time before/after recorded in the PR; the seeded-fixture
contract (`_TEST_DICT_TABLES`, advisory-lock comment) unchanged;
`test_migrations.py` untouched.

## 7. Auth (`auth/service.py`, `router.py`, `models.py`, `passwords.py`)

### Auth — verified good

Argon2id with a bounded dedicated executor (`passwords.py:23`), signed
identity with constant-time comparison and short-lived WS tickets, casefolded
email normalization, log events carry no identity claims (privacy tests pin
this). No changes needed beyond the findings above.

---

## 8. Domains (renovation, raw-materials, kppk, logistics, mappings)

### Domains — verified good (do not "fix")

- **raw-materials cell edits** batch-load movements/arms/prices up front and
  use the batched `get_leases` lease check (`service.py:403-421, 581-591`) —
  the pattern B-COLLAB-3 brings undo to.
- **renovation reads** use keyset pagination for the default order, one
  conditional-aggregate count query, one grouped facet scan with window
  totals, and closure-restricted recompute (`AUD-28`) — all measured and
  documented; the deep-OFFSET and count-per-window trade-offs are recorded
  owner decisions (§10.2, §10.5).
- **import apply** parses into a spool before the gate, uses transaction-local
  temp tables, one set-based `UPDATE ... FROM`, and pages written ids to
  recompute — RC-2/RC-3/RC-7 as documented.
- **logistics/mappings dictionary reads** re-read the (tiny) corporate `dict`
  tables per request — the caching deferral is a recorded owner decision
  (`docs/TODO.md` «Explicit product deferrals»), not a finding.
- **kppk** dictionaries follow the same cell/undo/journal plumbing; no new
  findings in the read paths skimmed.

---

## 9. Migrations & deploy

**Migrations — no new findings.** The index set matches the read scopes:
plan facet/sort indexes (`0025`, all leading with `plan_id`), rates
`(period_date, org_id)` (`0045`, with the measured 0.77→0.05 ms note), the
aggregate group index (`0051`), partial unique one-working/one-pending plan
indexes. The unique work-code index in metadata vs. the blocked 0042 rollout
is a documented maintainer gate (§10.7). Advisory lock keys are blake2b-based
and stable.

Production worker count and the multi-worker readiness checklist are in `docs/ARCHITECTURE.md`, “Deployment”.

**B-CORE-6 (P3) — Python 3.15 lazy imports as a startup experiment.**
Verified against the 3.15 release notes: PEP 810 `lazy` imports (explicit
`lazy` keyword / `-X lazy_imports=all`), `frozendict`, `sentinel`, UTF-8 by
default (PEP 686 — the codebase already passes explicit encodings where it
matters; no gaps found), PEP 798 unpacking in comprehensions, JIT 7–8 % on
x86-64 (not practical to adopt on the alpine image now). The worker startup
path imports the whole domain graph on every granian reload (observed in the
dev container's reload logs: each edit re-imports `src.main` → every router →
formula engine → openpyxl). Optional: measure `python -X importtime -c
"import src.main"`; if startup is material for dev reload loops and prod
restarts, mark the heavy leaves (`openpyxl`, `pyxlsb`, `granian`-independent
modules are already deferred via deferred imports in several places) `lazy`.
Do not adopt blindly — PEP 810 is module-scope-only and interacts with
import-time side effects this codebase has (`get_settings()` at import).

**Deploy — verified good.** The prod image runs as `appuser`, healthchecks
hit `/health` (10 s interval; `/ready` is additionally scraped by metrics),
`LOG_FILE` lives on the bind-mounted volume shared with exports/imports,
compose env explicitly separates container-side `POSTGRES_HOST`/`VALKEY_URL`
from `.env` (with the documented failure history in comments). The
`--allow-insecure-host` build deviation is a recorded owner decision (§10).

---

## 10. Owner decisions — do-not-redo list

The fixing agent must NOT treat these as findings; they are recorded owner
decisions (`docs/TODO.md`, `docs/LIMITS.md`, `docs/ARCHITECTURE.md`):

1. **Keep the modular monolith** — no microservice split; separate job
   workers are the only sanctioned topology change.
2. **Sorted windows keep SQL OFFSET** — the covering-index and cursor
   alternatives were measured and rejected by the owner (deep pagination
   3.2–3.8 s at 150k offset documented; revisit only with new measurements).
3. **No row/column/cell caps** on imports/exports; `rowIds` and filter
   `values` deliberately uncapped; `MAX_CELL_CHARS` removed.
4. **`data_jobs` admission limits** (8 global / 2 per user), 4 GiB ZIP
   ceiling, WS 500/1000 lease caps with explicit errors — approved Phase 9.
5. **Read cache policy** — cache only hot tables with a cheap data token; do
   not cache plan counts by timer or by a costlier token (tried and reverted).
6. **Legacy full-plan read** stays a compatibility endpoint with the 5000-row
   guard and `PLAN_FULL_READ_TOO_LARGE` contract.
7. **Prod Postgres upgrade, 0042/0043 rollout, off-host backups, RTO/SLOs,
   load certification, separate worker service, shared artifact storage** —
   owner gates; not agent tasks.
8. **Log privacy contract** — `SAFE_LOG_FIELDS`, no `logger.exception`, no
   exception text; any logging change must pass `tests/test_log_privacy.py`.
9. **XLSX container rules** — data descriptors, plain ZIP, 4 GiB ceiling,
   byte-fatal merge/row-order checks (COM-verified; do not "simplify").
10. **Infra/proxy limits** (nginx `client_max_body_size`, front proxy
    buffering) are deferred — out of backend scope.

## 11. Open questions for the maintainer

1. **B-TEST-1:** which schema-rebuild strategy is acceptable (template
   restore vs. test-grouping vs. nightly-only slow marks)?
2. **B-COLLAB-2:** confirm the `lease:renew` batching may revise the recorded
   P1-2 scope cut («renew stays per-cell»).

### Suite-time budget (B-TEST-1/2 tracking)

| Measure | Baseline 2026-12-05 | Target |
|---|---:|---:|
| Suite wall (memory backend, this machine) | 510 s | ≤ 300 s |
| Tests ≥ 2 s (setup-dominated) | 81 tests / 358 s | ≤ 20 tests |
| Slowest single test | 46.3 s (oracle benchmark) | ≤ 5 s in default suite |
| CI backend matrix (2 legs) | ~2 × suite | halves with the above |

Record the after-numbers in the PR body; do not claim a CI win without a
`ci.yaml` run.
