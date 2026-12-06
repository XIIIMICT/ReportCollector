# Backend audit & remediation guide — ReportCollector

Status: audit performed 2026-12-05 on `dev` (commit `ee67561`) by a dedicated
audit pass. Environment: Python 3.15.0, FastAPI 0.165.0, Starlette 1.10.0,
SQLAlchemy 2.1.9 / SQLModel 0.0.50, asyncpg 0.32.0, valkey-py 6.2.0, granian
2.8.9, PostgreSQL 19 (local/CI stands; prod still on 14 — owner gate, see
`docs/TODO.md`). Full suite measured locally: **889 passed / 17 skipped in
510 s** (`uv run --directory back pytest -q`, both stores' fixtures on the
memory backend).

## How to use this document

This file is a **prompt guide for a fixing agent**, in the same spirit as
`docs/FRONTEND-AUDIT.md`. Each finding carries: ID, priority (P1 fix soon /
P2 should fix / P3 cleanup), evidence (`file:line`), why it matters, a
suggested fix, and the guard that pins the result. Work through findings in
priority order **one logical task per branch** (`fix/<short>` from `dev`,
`git merge --no-ff` after green checks — `docs/WORKFLOW.md`).

Hard rules for the fixing agent:

- Never weaken a contract that is an **owner decision** (list in §10).
- User-facing strings stay Russian; code comments/docstrings/commits stay
  English (`docs/WORKFLOW.md`).
- Do not add a dependency for anything below; every fix uses the existing
  toolchain. If a fix needs a new dependency, stop and ask.
- Backend checks before delivery: `uv run --directory back ruff check --fix`,
  `ruff format`, `ty check`, `uv run --directory back pytest -q`; frontend
  `gen:openapi --check` if any response schema changed.
- Behavior changes update the matching `docs/` file **in the same change**;
  this audit file records status next to each finding when fixed.

Sections: [Summary](#0-summary) · [1 Core/HTTP](#1-core--http-layer) ·
[2 Collaboration](#2-collaboration-collabws-store-undo-access-journal-outbox) ·
[3 Durable jobs](#3-durable-jobs-commonjob--export--import) ·
[4 XLSX pipeline](#4-xlsx-pipeline-commonxlsx_streamxlsx_table) ·
[5 Observability](#5-observability-metrics-logging-alerts) ·
[6 Tests](#6-tests--suite-performance) · [7 Auth](#7-auth) ·
[8 Domains](#8-domains) · [9 Migrations/deploy](#9-migrations--deploy) ·
[10 Owner decisions to respect](#10-owner-decisions--do-not-redo) ·
[11 Open questions](#11-open-questions-for-the-maintainer)

---

## 0. Summary

| # | ID | Priority | Area | One line |
|---|---|---|---|---|
| 1 | B-CORE-1 | P1 | core | Auth rate limiter keys on the proxy IP in prod (`TRUSTED_PROXY_HOPS` undocumented, default 0) — all users share one 20/min bucket |
| 2 | B-CORE-2 | P2 | core | `@app.middleware("http")` (BaseHTTPMiddleware) wraps every request; the two other middlewares are already pure ASGI |
| 3 | B-CORE-3 | P2 | core | Rate-limit fail-open (`degraded`) is silent: metric has no dashboard panel and no alert |
| 4 | B-CORE-4 | P3 | core | Two `field_validator`s on `backend_cors_origins`: comma-separated origins skip trailing-slash normalization |
| 5 | B-CORE-5 | P3 | ops | Application log events never reach `docker logs`; `docs/COLLAB.md` diagnostics command returns nothing |
| 6 | B-COLLAB-1 | P1 | collab | `NoMappingsAccessError` missing from 3 WS except-tuples → revoked mappings admin gets 1013 loops instead of 4403 |
| 7 | B-COLLAB-2 | P2 | collab | `lease:renew` still per-cell (≤500 sequential EVALSHA + row locks every 10 s per socket) while acquire/release are batched |
| 8 | B-COLLAB-3 | P2 | collab | Undo/redo replay is N+1 over Valkey: per-cell `get_cell_state`+`get_lease` and per-cell `bump_cell_state` |
| 9 | B-COLLAB-4 | P2 | collab | Cell-change fan-out publishes 1 Valkey PUBLISH per edited cell (≤10 000 per raw-materials batch) and the outbox dispatches row-by-row |
| 10 | B-COLLAB-5 | P3 | collab | Disconnect cleanup releases leases one-by-one (2 RTTs per cell) |
| 11 | B-COLLAB-6 | P3 | collab | `lock_rows` advisory-lock ordering pattern is not planner-guaranteed |
| 12 | B-COLLAB-7 | P3 | collab | Dead Valkey-side undo/cell-state API (~15 methods) retained next to the PG journal; `JournalStore.__getattr__` blindly delegates |
| 13 | B-COLLAB-8 | P3 | collab | WS inbound path re-encodes every text frame to count bytes; room-section parsing duplicated inline |
| 14 | B-JOBS-1 | P1 | jobs | Legacy in-memory `ExportJobManager`/`export_table_or_job` has zero production callers — retire it |
| 15 | B-JOBS-2 | P2 | jobs | `DurableExportManager.stream_growing` reopens the artifact file for every 64 KiB chunk |
| 16 | B-OBS-1 | P2 | obs | 18 of 50 emitted metrics are absent from every dashboard and alert; concrete gaps listed |
| 17 | B-OBS-2 | P2 | obs | `RotatingFileHandler` writes synchronously on the event loop; no QueueHandler/QueueListener |
| 18 | B-TEST-1 | P1 | tests | 71 % of suite wall time (358 s of 507 s) is 81 tests each rebuilding the schema through the full alembic chain |
| 19 | B-TEST-2 | P2 | tests | 46 s oracle benchmark test runs inside the default suite (twice in CI matrix) |
| 20 | B-TEST-3 | P3 | tests | Benchmark/scratch clutter in `back/` root (coverage dumps, probes) and repo root (`img.tar`, `rc.zip`) |
| 21 | B-AUTH-1 | P2 | auth | `GET /me` performs an UPDATE + COMMIT on every page load (`last_authenticated_at` bump in a read path) |
| 22 | B-AUTH-2 | P3 | auth | Email lookups use `lower(email)` with no functional index; uniqueness is case-sensitive while lookups are case-insensitive |
| 23 | B-AUTH-3 | P3 | auth | Local login timing reveals unknown emails (no dummy Argon2 verify) |
| 24 | B-AUTH-4 | P3 | auth | Any project admin can reset any account's local password (cross-project power) — confirm intent |
| 25 | B-DOM-1 | P2 | renovation | «Тип строки» facet counts aggregates by executing the full ~200-expression GROUP BY and materializing every group |
| 26 | B-DOM-2 | P3 | renovation | Aggregate `string_agg` has no ORDER BY → non-deterministic comma-separated label order per request |
| 27 | B-DOM-3 | P3 | renovation | `update_movement_cells` takes the project gate manually while `update_price_cells` uses `@project_write` |
| 28 | B-CORE-6 | P3 | core | Consider PEP 810 lazy imports (Python 3.15) for worker startup/hot-reload import cost — measure first |
| 29 | B-DEP-1 | P3 | deploy | Prod granian runs ONE worker (Dockerfile CMD); the single-worker decision is only a code comment — document + verify multi-worker readiness |

Fix-order recommendation: B-COLLAB-1 → B-CORE-1 → B-JOBS-1 → B-TEST-1 →
B-TEST-2 → B-AUTH-1 → B-COLLAB-2/3/4 → B-DOM-1 → B-OBS-1/2 → the P3 cleanup
batch (B-CORE-2 can ride with any core branch).

---

## 1. Core / HTTP layer

### B-CORE-1 (P1) — Auth rate limiter shares one bucket behind the proxy, and the knob is undocumented

**Evidence.** `back/src/config.py:61` (`trusted_proxy_hops` default 0),
`back/src/main.py:50-66` (`_client_key` uses the socket peer unless
`TRUSTED_PROXY_HOPS>0`). `TRUSTED_PROXY_HOPS` appears **nowhere** in
`.env.example`, `docs/ARCHITECTURE.md`, `docs/WORKFLOW.md` or the deployment
docs. Production topology is browser → nginx → back (ARCHITECTURE.md
«Deployment»), so with the default every client is keyed under nginx's IP and
the whole site shares `auth_rate_limit_max` = 20 logins/min. The CI stand hit
exactly this class of problem and worked around it by raising the limit to
1000 (`infra/compose.ci.yaml`, comment «the production default of 20/min would
rate-limit a sequential 43-test smoke run») — the fix made the bucket larger
instead of per-client.

**Why it matters.** Two failure modes in prod: (a) one abusive client consumes
the shared bucket and locks out every user; (b) normal usage (>20 logins/min
site-wide) produces spurious 429. Both are invisible today:
`auth_rate_limit_events_total{outcome="rejected"}` is not alerted (see
B-OBS-1).

**Fix.**
1. Add `TRUSTED_PROXY_HOPS` to `.env.example` with the nginx-topology note
   (prod value 1), and document it in `docs/ARCHITECTURE.md` next to
   `BACKEND_CORS_ORIGINS`.
2. Set it in the deployment `.env` (owner confirmation, §11).
3. Guard: extend `back/tests/test_rate_limit.py` with a case asserting that
   with `trusted_proxy_hops=1` two requests carrying different right-most XFF
   entries get independent buckets, and that the current default behavior is
   unchanged when the header is absent.

**Status: fixed (code/docs/guard).** `TRUSTED_PROXY_HOPS` is documented in
`.env.example` and `docs/ARCHITECTURE.md` (prod 1 behind nginx, 0 locally) and
a client-bucket separation test was added. The operator must still set the
value in the production `.env`.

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

### B-CORE-4 (P3) — CORS origin normalization misses the comma-separated path

**Evidence.** `back/src/config.py` registers two `mode="before"` validators
for `backend_cors_origins`: `_normalize_cors_origins` (strips trailing `/`)
and `parse_backend_cors_origins` (JSON-list or comma-split). For a
comma-separated string the first validator's `json.loads` fails and returns
the raw string, and the second splits items **without** stripping `/` —
`https://host/,http://x` keeps the slash and the WS origin check
(`src/collab/ws.py:577-586`) then rejects the browser.

**Why it matters.** Low: compose always derives a JSON list. But the
back/AGENTS.md landmine #1 (`AUTH_APP_ORIGIN` slash) is exactly the class of
bug this validator exists to prevent; the comma path silently reintroduces it.

**Fix.** Merge into one validator: parse first, normalize every item
afterward. Guard: a unit case in `tests/test_config.py` for
`"https://a/, https://b"` → `["https://a", "https://b"]`.

**Status: fixed.** One validator parses JSON/comma input and then strips
slashes from every origin; `tests/test_config.py` covers both env forms and
`docs/ARCHITECTURE.md` records the contract.

### B-CORE-5 (P3) — Structured app events never reach container stdout

**Evidence.** `configure_application_logging` (`src/app_logging.py:147-180`)
attaches only the file handler; no stream handler exists. `docker logs
rc-back` over 48 h contains 0 real `collab.ws_*` events (the 16 grep hits were
traceback lines matching the pattern coincidentally), while the log file holds
814. `docs/COLLAB.md` «Deployment and WS diagnostics» instructs `docker logs
rc-back | grep "collab.ws"` — that command returns nothing.

**Fix.** Either (a) document in `COLLAB.md` that the file (via Alloy/Grafana)
is the only source, or (b) add a second stream handler at INFO (respecting
`JsonFormatter`) so `docker logs` works — owner's choice, §11. Option (a) is a
docs-only change; option (b) doubles log volume on stdout.

**Status: fixed (option a, owner decision).** `docs/COLLAB.md` now points
diagnostics at `LOG_FILE`/Loki and explains why `docker logs rc-back` has no
application events. No stream handler was added; stdout volume is unchanged.

---

## 2. Collaboration (`collab/ws.py`, `store.py`, `undo.py`, `access.py`, `journal.py`, `outbox.py`)

### B-COLLAB-1 (P1) — `NoMappingsAccessError` is missing from three WS except-tuples

**Evidence.** The handshake catch list includes it
(`src/collab/ws.py:557-564`), but:
- `_writer`'s except tuple (`ws.py:369-375`) does not;
- the `_handle_message` caller's tuple (`ws.py:720-726`) does not;
- `RoomAccess.filter_messages`'s tuple (`src/collab/access.py:317-323`) does
  not.

`NoMappingsAccessError` subclasses `ValueError` (checked:
`src/mappings/errors.py`), so it escapes the `except Exception` handlers'
*classification* only in the sense of falling through to the generic `except
Exception` in `_writer` (→ close 1013 `writer_error`) and in `filter_messages`
it **aborts the whole batch** (not caught at all → propagates into
`_writer`/`_relay`). Consequence: when a «Мэппинги» admin's access is revoked
mid-session, instead of the clean 4403 `access_denied` close the socket dies
with 1013/relay failure; the client reconnects, re-resolves (fine at
handshake), and the next filtered message kills it again — a reconnect loop,
plus a `collab.ws_writer_failed` failure log per cycle.

**Why it matters.** This is precisely the «two easy-to-miss WS edits» trap
documented in `docs/COLLAB.md` («Adding a project…») — the mappings project
added a third site that was missed. Same latent risk for every future
project-specific `No*AccessError`.

**Fix.**
1. Add `NoMappingsAccessError` to the three tuples.
2. Structural fix so this cannot recur: define one shared tuple
   (e.g. `PROJECT_ACCESS_ERRORS` in `src/common/section_policy.py` or
   `src/collab/access.py`) aggregating every project's `No*AccessError`, and
   use it in all four sites (`_serve_room`, `_writer`, `_handle_message`
   caller, `filter_messages`). New projects then extend one constant.
3. Guard: `tests/test_access_ws.py` — add a case: mappings admin socket, revoke
   the role in the DB, push a `cell:changed` through the room → assert close
   code 4403 and no `writer_error` disconnect.

**Status: fixed.** `PROJECT_ACCESS_ERRORS` now lives in `collab/access.py` and
is used by all four catch sites; `NoMappingsAccessError` is included. Guarded
by `tests/test_mappings_ws.py` (tuple membership + revoked-admin fan-out).
`docs/COLLAB.md` records the one-constant rule.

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

### B-COLLAB-6 (P3) — `lock_rows` deadlock-ordering pattern is not planner-guaranteed

**Evidence.** `src/collab/locking.py:28-39`: `SELECT pg_advisory_xact_lock(key)
FROM (SELECT key FROM unnest(...) AS locks(key) ORDER BY key) AS ordered`.
PostgreSQL does not contractually guarantee that target-list function
evaluation follows subquery ORDER BY (the planner may flatten/reorder);
every caller passes sorted keys already (the function sorts), but the sort in
the SQL text is the only in-database defense.

**Fix.** Make the ordering explicit and unflattenable:
`WITH ordered AS MATERIALIZED (SELECT key FROM unnest(CAST(:keys AS bigint[]))
AS k ORDER BY key) SELECT pg_advisory_xact_lock(key) FROM ordered`.
Behavioral no-op; guard is `tests/test_backend_guarantees.py` concurrency
cases plus a comment in `docs/COLLAB.md` «lock semantics».

**Status: fixed.** `lock_rows` uses an `ORDER BY`-sorted `MATERIALIZED` CTE; a
SQL-text guard in `tests/test_backend_guarantees.py` pins the shape and
`docs/COLLAB.md` records it.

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

### B-COLLAB-8 (P3) — WS inbound-path micro-nits

**Evidence.**
- `ws.py:669-675`: bytes frames decode to str, then `len(raw.encode("utf-8"))`
  re-encodes every message only to count bytes; the byte length is already
  known for the `raw_bytes` branch.
- `ws.py:676, 694`: `room.split(":")[1] ... if ":" in room else "unknown"` is
  duplicated inline while `RoomManager._room_section` (ws.py:236-245) exists.

**Fix.** Count `len(raw_bytes)` when bytes are present (encode only for text
frames), and route both sites through `_room_section` (make it a module
function). Pure refactor; guard = existing `tests/test_collab.py` +
`tests/test_log_privacy.py` sentinels.

**Status: fixed.** Bytes frames use their known length; both room-section
sites go through the module-level `_room_section` helper (the manager keeps an
alias). `tests/test_collab.py` and `tests/test_log_privacy.py` stay green.

---

## 3. Durable jobs (`common/job_*`, `durable_*`, `export_jobs`, `query_exports`)

### B-JOBS-1 (P1) — The legacy in-memory export manager is dead production code

**Evidence.** `export_table_or_job` and `table_export_jobs`
(`src/common/export_jobs.py:501-568`) have **zero callers** outside that file
(grep over `src/` and `tests/` confirms; the generic table path actually in
use is `query_export_response` → `DurableExportManager` in
`src/common/query_exports.py`). `TableExportSpec.rows` additionally
materializes every row as pydantic models in the API process — the exact
pattern the durable query-spec path was built to remove. `docs/TODO.md`
already carries «Retire compatibility synchronous export routes and the
unused in-memory manager after confirming no consumers need them» — this
audit confirms the consumers are absent.

**Fix.**
1. Delete `ExportJobManager`, `ExportJob` legacy fields only it uses
   (`artifact_key` is shared — keep), `TableExportSpec`,
   `_generate_table_file`, `table_export_jobs`, `export_table_or_job`, and
   the re-exports of `JOB_TTL_SECONDS`/limits from `export_jobs.py` (update
   importers to `job_contracts`). Check `tests/test_export.py` /
   `tests/test_export_jobs.py` for fixtures over the legacy surface and move
   assertions onto the durable manager.
2. Keep `ExportJob`, `ExportSpec`, `part_path`/`final_path`, `export_dir`,
   `ExportJobRead` — the durable stack uses them.
3. Docs: mark the TODO item done; note in `docs/ARCHITECTURE.md` «Export
   jobs» that every table export is now either inline (≤5000) or a durable
   query job.
**Guard.** `tests/test_durable_exports.py`, `tests/test_export.py`,
`tests/test_export_jobs.py`; full suite.

**Status: fixed.** The in-memory manager, table spec, generic table generator
and `export_table_or_job` are gone; the legacy test file was removed and the
remaining importers use `job_contracts`. `docs/TODO.md` and
`docs/ARCHITECTURE.md` now state that every export is inline or a durable
query job. Guard: durable/export/log-privacy tests (41 passed).

### B-JOBS-2 (P2) — Growing-download streamer reopens the artifact file per chunk

**Evidence.** `src/common/durable_exports.py:306-311`
(`_read_chunk`: open → seek → read 64 KiB → close per call) invoked from
`stream_growing` (`:283-303`) once per yielded chunk, plus a second attempt on
the final path when empty. For a 523 MB export that is ~8 000 open/close
syscall pairs; each `asyncio.to_thread` hop adds scheduling latency per chunk
as well.

**Fix.** Keep a per-download file handle open in the generator (open once,
read until EOF, reopen only on `FileNotFoundError` — the rename race the code
already handles). Preserve the "pin first attempt" semantics exactly. Guard:
`tests/test_durable_exports.py::test_download_refuses_to_join_attempts` and
`test_actual_subprocess_generates_valid_plan` stay green; add a
chunk-continuity assertion (byte offsets) if not present.

**Status: fixed.** `stream_growing` keeps one descriptor per pinned artifact,
reopens only on a path change/rename race and closes it in `finally`. The
attempt-pinning tests remain green and a new byte-continuity test covers the
64 KiB chunk boundaries.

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

### B-OBS-2 (P2) — Log writes are synchronous on the event loop

**Evidence.** `src/app_logging.py:171-179`: a single
`RotatingFileHandler` attached to the `reportcollector` logger; every
`log_event`/request log line performs a blocking `write()` (and potentially a
rotation — rename + stat of 5 files) inside whichever coroutine logs, on the
ASGI event loop.

**Why it matters.** Python's logging docs recommend `QueueHandler` +
`QueueListener` for asyncio services; the direct cost per line is small, but
rotation is the spike (measured 174 MB/33 h in dev — rotation happens daily
under load). WS-heavy moments (presence bursts already coalesced) are exactly
when log volume spikes.

**Fix.** Wrap in `logging.handlers.QueueHandler` + a `QueueListener` thread
started in `configure_application_logging` and stopped via `atexit`; keep
`JsonFormatter` and the file handler unchanged. Ensure tests that assert log
content flush the queue (`QueueListener` with `respect_handler_level=False`,
and a flush hook or `queue.join()` in teardown). Guard:
`tests/test_log_privacy.py` (AST sentinels must still pass — the formatter is
untouched), `tests/test_observability.py`.

**Status: fixed.** `configure_application_logging` now puts records on a
bounded queue and writes them from a `QueueListener` thread; `JsonFormatter`
and the rotating file handler are untouched. `flush_application_logs()` drains
the queue for tests, and a privacy-test guard pins that queued lines reach the
file. No stdout handler was added (owner chose file + Loki).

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

### B-TEST-2 (P2) — A 46 s benchmark lives in the default suite

**Evidence.** `tests/test_existing_code_oracle.py::test_large_plan_preflight_keeps_exact_totals_with_a_bounded_heap`
= 46.28 s (tracemalloc over a 150k-code plan × 300k-row workbook), collected
in every PR run and in **both** CI store legs (≈93 s of CI per PR). The
other benchmark harnesses (`benchmark_*` modules) are argparse mains and are
not collected — only this test crosses the line.

**Fix.** Split: keep a cheap correctness slice (e.g. 10k codes, <3 s) in the
default suite asserting exact totals; move the 150k/300k measurement to the
nightly heavy suite (`nightly.yaml` already runs the full matrix) or behind
`@pytest.mark.slow` + env opt-in. Update `docs/DATA-JOBS.md` RC-2 pointer to
name where the measurement lives.
**Guard.** Exact-total assertions preserved in the fast slice; nightly runs
the heavy one.

**Status: fixed.** A fast 10k/15k correctness test stays in the default suite;
the 150k/300k `tracemalloc` case is `@pytest.mark.slow`, deselected by default
and included by the nightly workflow (which clears `addopts`). `docs/DATA-JOBS.md`
names where the measurement lives.

### B-TEST-3 (P3) — Scratch clutter

**Evidence.** Untracked (ignored by the deny-all `.gitignore`, verified
`git status` clean): `back/coverage-data-memory*`, `coverage-data-valkey*`
(6 files ≈ 1.4 MB each), `back/_nm_check.py`, `back/_refs.json`,
`back/timing_probe.py`, `back/dicts.sql`, `back/enterprises.json`, repo-root
`img.tar` (76 MB), `rc.zip` (2.3 MB), `quality-back.json`, `.cloud-attachments/`,
`back/logs/kppk-back-tests.log`. AGENTS.md forbids throwaway helpers becoming
the next agent's cleanup job — several of these already are.

**Fix.** Ask the maintainer, then delete the probe scripts and coverage
dumps; keep `dicts.sql`/`enterprises.json` only if a seed references them
(grep first — `just seed-dev-dict` uses `src/scripts/seed_dev_dict.py`, check
whether these root files feed anything). Local hygiene only; no repo change.

**Status: cleaned locally (owner approved 2026-12-06).** Deleted the 7
`back/coverage-data-*` dumps, `back/_nm_check.py`, `back/_refs.json`,
`back/timing_probe.py`, `back/enterprises.json`, repo-root `img.tar` (73 MB),
`rc.zip`, `quality-back.json` and the empty `.cloud-attachments/`. Kept
`back/dicts.sql` — it is referenced by `docs/DOMAINS.md`, `back/AGENTS.md` and
`back/src/logistics/dictionaries.py` as the documented shape of the external
`dict` schema. `front/img.tar` is a separate OCI image tarball with different
provenance and was not part of this finding; left untouched. No repo change.

---

## 7. Auth (`auth/service.py`, `router.py`, `models.py`, `passwords.py`)

### B-AUTH-1 (P2) — `GET /me` is a write path

**Evidence.** `src/auth/service.py:210-227` (`upsert_current_user`): with
`create=False` (the `GET /me` route, `router.py:136-153`) an **existing** user
still gets `last_authenticated_at = datetime.now(UTC)`, `session.add`,
`flush` and an unconditional `session.commit()`. `last_authenticated_at`
changes on every call, so every `/me` request — the frontend calls it on every
page load — emits an `UPDATE app_users` + commit (WAL churn, lock traffic,
HOT-chain work), and `updated_at`-style audit columns on the account move too.

**Fix.** Split the concern: the identity refresh + `last_authenticated_at`
stamp belongs to actual authentication events (login/callback), not to reads.
Concretely: in `upsert_current_user`, when the user already exists, compare
the incoming claims with the stored ones and skip the flush/commit entirely
when nothing differs and `create=False`; move the
`last_authenticated_at` stamp into the local-login path and the Keycloak
callback. Keep `create=True` behavior unchanged.

**Guard.** A test asserting the second consecutive `GET /me` performs no SQL
writes (assert via the session's connection event counter or by checking
`updated_at`/`last_authenticated_at` stay unchanged); all `test_auth_scenario.py`
cases stay green.

**Status: fixed.** `upsert_current_user` now computes `needs_write` and, on a
`create=False` read with unchanged identity claims, returns the fetched user
without `session.add`/`flush`/`commit` — no `UPDATE app_users` on repeated
`/me`. Claims are still refreshed when they genuinely change (blocked-user
detection preserved), and `last_authenticated_at` is stamped only on real
authentication events (`create=True`: local login, first project access);
the Keycloak callback itself performs no DB write. `GET /me` still emits SQL
SELECTs for identity/access, but no write. Guards:
`tests/test_auth_scenario.py::test_me_is_read_only_for_existing_users`
spies on `before_cursor_execute` and fails on any DML against `app_users`
while two consecutive `/me` calls run; `tests/test_local_login.py::test_local_login_stamps_last_authenticated_at`
pins that the real login path still stamps the time. The stale
`test_admin_reads_users_dictionary` assumption was updated to trigger a real
auth event before asserting the timestamp.

### B-AUTH-2 (P3) — Case-insensitive lookups against a case-sensitive index

**Evidence.** `src/auth/service.py:312` and `:589` filter
`func.lower(col(User.email)) == ...`; `src/auth/models.py:46` declares a
plain case-sensitive unique index on `email`. The predicate cannot use the
index (seq scan), and the uniqueness contract is only correct because every
writer routes through `normalize_email` — a path that skips it could insert
two emails differing only by case.

**Fix (pick one).** Either compare `col(User.email) == normalize_email(email)`
(stored values are already lowercase; add a comment that normalization is the
invariant) — zero migration — or add a functional unique index
`lower(email)` in a migration and keep the `lower()` lookups. Tiny table, so
this is a cleanliness/correctness fix, not a performance one.

**Status: fixed.** Input is normalized first and compared to the stored
lowercase value exactly, so the unique index is usable. A SQL-spy test in
`tests/test_auth_scenario.py` pins the absence of `lower()`.

### B-AUTH-3 (P3) — Local login user-enumeration timing

**Evidence.** `authenticate_local_user` (`service.py:300-355`): an unknown
email raises immediately (no Argon2 work, fast 401), a known email runs a
deliberately expensive verify (~50–100 ms). The response-time difference
enumerates registered emails. Mitigated by the rate limiter (B-CORE-1 fix
required for the limiter to mean anything in prod).

**Fix.** On the unknown-user path run `verify_password_async` against a fixed
dummy PHC hash before raising, equalizing the timing. One constant + three
lines; note it in the same branch as B-CORE-1 (both touch the login path).

**Status: fixed.** Unknown emails run the same Argon2 verify against a fixed
dummy verifier; `tests/test_auth_scenario.py` pins the call. Rate-limit
configuration remains a separate finding.

### B-AUTH-4 (P3, owner question) — Cross-project password reset

**Evidence.** `src/auth/router.py:128`: the admin check is
`any(ProjectRole.ADMIN.value in project.roles for project in current.access)`
— an admin of ANY project may reset the local password of ANY account
(including accounts they have no project link to).

**Fix.** Confirm the intent with the maintainer (§11). If account-level power
is intended, document it; if not, scope the check to projects the target user
shares with the caller.

**Status: accepted as-is (owner decision 2026-12-06).** The permission model is
account-wide: any active admin of any project may set or clear the local
password of any account, including accounts they have no project link to. The
check in `router.py:128` is intentionally `any(… ADMIN … in current.access)` —
there is no scope to shared projects and no additional check that the target
user shares a project with the caller. This is a deliberate simplification:
report collectors are internal, and the admin role is treated as trusted
account-level authority. Local-only: with Keycloak enabled the password is
ignored and the frontend does not call `POST /auth/users/{id}/password`.
Documented in `docs/ARCHITECTURE.md` under «API»; no code change.

### Auth — verified good

Argon2id with a bounded dedicated executor (`passwords.py:23`), signed
identity with constant-time comparison and short-lived WS tickets, casefolded
email normalization, log events carry no identity claims (privacy tests pin
this). No changes needed beyond the findings above.

---

## 8. Domains (renovation, raw-materials, kppk, logistics, mappings)

### B-DOM-1 (P2) — The «Тип строки» facet pays the full aggregate query for a two-option count

**Evidence.** `src/renovation/plan_facets.py:140-144`: for the virtual
`__row_type` column the code computes `aggregate_count = len(await
read_plan_aggregates(...))`. `read_plan_aggregates`
(`plan_aggregates.py:55-91`) builds a GROUP BY over the whole plan with ~200
aggregate expressions — `sum(...)` per numeric field, `string_agg(DISTINCT
cast(...))` per text field, `min/max` dates — and materializes every group
row into pydantic models, only to take `len()` of the result. The detail count
next to it is a plain `count(*)`.

**Why it matters.** The aggregate GROUP BY is indexed (0051), but the ~200
aggregate expressions (notably `string_agg(DISTINCT ...)` sorts over text)
make this the most expensive way to answer "how many groups exist". The facet
popover for «Тип строки» triggers it on every open, and the workspace calls
the facet endpoint per column.

**Fix.** Add a dedicated counter:
`SELECT count(*) FROM (SELECT 1 FROM r_plan_rows WHERE <same scope> GROUP BY
process_position, inventory_number, work_category_id) g` (one scan, no
aggregate expressions, no rows transferred). Keep `read_plan_aggregates` for
the grid's aggregate rows. Guard: `tests/test_renovation_api.py` facet cases
for `__row_type` unchanged; add an assertion the counting path issues no
`string_agg` (SQL text assertion or monkeypatch).

**Status: fixed.** `count_plan_aggregate_groups` runs a bare `GROUP BY` count
query with the same plan/asset scope; the facet no longer materializes
aggregate rows. Guarded by a SQL-spy test in `tests/test_renovation_api.py`.

### B-DOM-2 (P3) — Aggregate `string_agg` output order is unspecified

**Evidence.** `plan_aggregates.py:66, 74-76`:
`string_agg(distinct(...), ',')` without `ORDER BY` — PostgreSQL gives no
order guarantee, so the comma-joined text values of one group can differ
between identical requests. Reference labels are re-sorted in Python
(`:101-106`), but plain text/boolean columns rely on the DB order.
Deterministic output matters: the grid renders these values and the e2e
selectors were just aligned against them (commit `a3e520a`).

**Fix.** `string_agg(..., ',' ORDER BY 1)` (or the underlying column) in both
places. Same-row scan cost. Guard: a test asserting stable output across
repeated reads with a shuffled-seed fixture.

**Status: fixed.** Text, boolean and reference values use
`array_agg(DISTINCT … ORDER BY …)` and are joined/sorted in Python, so repeated
reads return identical strings. Guarded by `tests/test_renovation_api.py` and
documented in `docs/GRID.md`.

### B-DOM-3 (P3) — Gate-taking style is inconsistent between the two «Сырьё» write paths

**Evidence.** `update_price_cells` uses `@project_write(RAW_MATERIALS_PROJECT_KEY)`
(`service.py:487-488`) while `update_movement_cells` calls
`await lock_project(...)` manually at the top (`service.py:392`). Behavior is
identical (shared gate); the asymmetry only obscures where the lock is taken.

**Fix.** Decorate `update_movement_cells` with `@project_write` and drop the
manual call (verify the lock position relative to `lock_rows` stays first).
Pure refactor; `tests/test_raw_materials.py` is the guard.

**Status: fixed.** Both write paths relied on `@project_write` **and** called
`lock_project` manually; the duplicate manual calls are gone, leaving the
decorator as the single gate and the undo/row locks inside each function.
`tests/test_raw_materials.py` stays green.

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

**B-DEP-1 (P3) — Single-worker production is implicit.**
`back/Dockerfile:42` runs `granian --interface asgi src.main:app` with no
`--workers`, while CI exercises two workers on purpose
(`infra/compose.ci.yaml` comment). The multi-worker readiness of every
in-process mechanism is actually good news worth recording: the outbox
dispatcher and job managers serialize via PostgreSQL advisory locks, room
fan-out goes through Valkey pub/sub, the read cache keys on data tokens — the
only genuinely per-process state is the fallback rate limiter (B-CORE-3) and
the legacy in-memory export manager (deleted by B-JOBS-1). Fix: document the
single-worker decision and the multi-worker checklist in
`docs/ARCHITECTURE.md` («Deployment»), and keep the fallback-limiter warning
alert so a future worker-count raise is observable.

**Status: no change — keep one worker (owner decision 2026-12-06).** Researched
whether more prod workers help. Granian's own guidance prefers 1 worker per
container in containerized deployments (scale containers instead of workers);
the workload is I/O-bound, so under the GIL extra worker processes add no
throughput for pure asyncio I/O. The only multi-core saturation signal (2
workers ≈5 cores) came from the scaled-down k6 stand at N=200 presence clients
(`docs/LOAD-BASELINE.md`), not prod — there is no prod telemetry and all load
targets remain ASSUMPTIONS (`docs/LOAD-PROFILES.md`). Raising `--workers`
would duplicate the ~1 GiB per-worker RSS and the per-process fallback rate
limiter with no evidenced prod benefit, so no new measurement was warranted.
Decision and the multi-worker checklist are documented in `docs/ARCHITECTURE.md`
«Deployment»; CI keeps its 2-worker readiness test; the fallback-limiter alert
stays so a future raise is observable.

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

1. **B-CORE-1:** what is the production `TRUSTED_PROXY_HOPS` value behind the
   central nginx stack (and the standalone `just proxy-stand` dev stand)?
   Setting it in `.env` is required for the fix to matter.
2. **B-CORE-5:** should app events also go to `docker logs` (stream handler),
   or should `docs/COLLAB.md` point at Grafana/Loki only?
3. **B-JOBS-1:** confirm no external consumer relies on the legacy
   `POST /plan/export` inline endpoints beyond the documented compatibility
   stance (the *router* endpoints stay per owner decision; only the dead
   in-memory manager is removed).
4. **B-TEST-1:** which schema-rebuild strategy is acceptable (template
   restore vs. test-grouping vs. nightly-only slow marks)?
5. **B-COLLAB-2:** confirm the `lease:renew` batching may revise the recorded
   P1-2 scope cut («renew stays per-cell»).
6. **B-TEST-3:** may the untracked probe files in `back/` and repo root be
   deleted locally? **Resolved 2026-12-06: approved; junk deleted locally,
   `back/dicts.sql` kept (documented `dict` schema).**
7. **B-AUTH-4:** is any-project-admin resetting any account's local password
   the intended power model, or should the reset be scoped to shared projects?
   **Resolved 2026-12-06: keep as-is (account-wide admin authority), documented.**
8. **B-DEP-1:** is single-worker prod the deliberate target (document it), or
   should `--workers 2` be evaluated (the collab/job mechanisms are already
   multi-worker-safe)? **Resolved 2026-12-06: keep one worker; researched and
   documented in ARCHITECTURE.md «Deployment».**

---

## 12. Verification checklist for the fixing agent

After each finding's branch, before requesting review:

1. `uv run --directory back ruff check --fix && uv run --directory back ruff format && uv run --directory back ty check`
2. `uv run --directory back pytest -q` — and, for store-dependent changes
   (collab, jobs, cache), both matrices
   (`TEST_COLLAB_BACKEND=memory` / `valkey` with the disposable
   `TEST_VALKEY_URL=redis://127.0.0.1:16379/15` + `TEST_VALKEY_RESET=1`).
3. If a response schema changed: `bun run --cwd front gen:openapi` and commit
   the regenerated `front/src/shared/api/generated/openapi.d.ts` (CI checks
   freshness).
4. Docs updated in the same change (`docs/COLLAB.md`, `docs/LEASE-BATCHING.md`,
   `docs/DATA-JOBS.md`, `docs/ARCHITECTURE.md`, `docs/TODO.md` — whichever the
   finding names), plus the status line in this file.
5. Log-privacy contract untouched → `tests/test_log_privacy.py` must pass
   unmodified; if a change touches logging, re-read the AST sentinels first.
6. No new dependency without an explicit maintainer approval; no debug
   artifacts; one logical change per commit with Why/What/Verified in the body.

### Suite-time budget (B-TEST-1/2 tracking)

| Measure | Baseline 2026-12-05 | Target |
|---|---:|---:|
| Suite wall (memory backend, this machine) | 510 s | ≤ 300 s |
| Tests ≥ 2 s (setup-dominated) | 81 tests / 358 s | ≤ 20 tests |
| Slowest single test | 46.3 s (oracle benchmark) | ≤ 5 s in default suite |
| CI backend matrix (2 legs) | ~2 × suite | halves with the above |

Record the after-numbers in the PR body; do not claim a CI win without a
`ci.yaml` run.

---

*(End of audit. Findings B-CORE-1…B-DEP-1, 29 items total: 4 × P1, 11 × P2,
14 × P3, plus two optional P3 notes in §4 that are deliberately not numbered.)*
