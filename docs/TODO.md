# ReportCollector — remaining engineering work

Track open work, deployment acceptance and explicit product deferrals here.
Outstanding backend audit findings are in `docs/BACKEND-AUDIT.md`.

## P0 — release acceptance and deployment

- [ ] Run the target-host XLSX export and independent open at 306k rows (`docs/XLSX_EXPORT_SIZE_BASELINE.md`).

- [ ] **PostgreSQL 19 production upgrade — OWNER GATE, NOT PERFORMED.** The
  dependency wave recreated only the disposable local/CI stands on
  `postgres:19-alpine` and reseeded them; the production server stays on
  PostgreSQL 14. A live major upgrade needs an approved dump/restore (or
  `pg_upgrade`) window, and a 19-created dump must not be assumed restorable
  into 14. Durable pins and the compatibility caveat — `docs/WORKFLOW.md`,
  `docs/RUNBOOKS.md`.
- [ ] **Work-code uniqueness rollout (0042/0043, maintainer gate).** Uniqueness
  applies within a single `r_plans.id`. A repeated code rejects the whole
  workbook. Back up `r_plan_rows`, review and clean duplicates in the target
  plan, rerun the read-only audit until empty, then approve a maintenance
  window before migration. Revision 0043 depends on 0042. Procedures and
  disposable-stand evidence are in `docs/DATA-JOBS.md`, “Work-code uniqueness
  rollout” and “RC-5 rollout evidence”.

- [ ] **RC-5 harness added; local evidence captured, target-host gates OPEN.**
  `back/tests/benchmark_rollout_workload.py` seeds a synthetic sparse 306k-row
  plan in a disposable `rc_workload*` schema and measures windows (head/deep/
  filtered), facets (plain + search), aggregates, full export row streaming,
  a filtered XLSX workbook and the existing inspect/apply benchmark, with
  p50/p95/p99, RSS/CPU, pool-acquire and Lock-wait samples, exact environment
  and commit. Captured on the disposable CI stand, not production:
  `docs/ROLLOUT_WORKLOAD_2026-11-27.json`. Still OPEN (need the target host /
  operator): KPPK slices with corporate `raw.kppk_*` dumps, authenticated
  multi-client collaboration/WS fan-out, worker restart under a real supervisor,
  queue wait under load, dropped sockets behind the load balancer, and the
  full ~3.3 GB 306k-row XLSX download. Retain EXPLAIN evidence in
  BACKEND_QUERY_PLANS_2026-10-29.json and extend it to filtered/cursor
  workloads; the successful full-plan browser download on 2026-10-30 remains a
  functional check, not a concurrency baseline.
- [ ] Deploy shared artifact storage for all backend replicas (shared
  EXPORT_DIR/IMPORT_DIR or object storage). Verify download/retry after replacing
  the originating worker, retention, cleanup and storage failure behavior.
- [ ] Separate durable job supervisors from API lifespan into a dedicated worker
  service. Retain leases/fencing and prove restart recovery in the deployment.
  Define a consistent global CPU/RAM budget plus per-kind concurrency; admission
  uses `MAX_ACTIVE_JOBS` globally and per-call limits in the repositories.
- [ ] Verify the locked hosted CI run and production image/migration/browser
  gates after push. Align reverse-proxy upload, response and timeout limits with
  application settings. Agree SLOs, availability and **RTO** with the operator:
  RPO is now an implemented assumption of **≤ 24 h** (daily verified full dump,
  P1-8), not an agreed contract — evidence and escalation in `docs/RUNBOOKS.md`.

## P1 — backend correctness and bounded work

- [ ] Finish plan preflight as one bounded worker operation: persist the bounded
  validation result and validate missing catalog definitions explicitly. The
  existing-code lookup is now bounded too (RC-2), the request DB session is
  released before CPU parsing, and issue lists are capped at 1000 per category
  with exact totals (`docs/LIMITS.md`). Row/column caps are intentionally not
  introduced (streaming parsers, no evidence for a business maximum).

- [ ] Measure lookup/cache latency after the 0042/0043 rollout.

- [ ] Measure long transaction/project-gate/row-lock contention on a big import
  IN PRODUCTION. The recompute is narrowed to the rows the load wrote (and only
  changed rows are updated), and RC-3 added bounded staging, parse-before-transaction
  and phase metrics for parse/staging/gate-wait/gate-hold/apply/recompute/commit/
  finalization; the synthetic before/after numbers are in `docs/DATA-JOBS.md`.
  A real large plan, multi-replica contention and worker-heartbeat interaction
  are still unmeasured. This performance work is separate from the deferred
  concurrent-edit conflict policy.

- [ ] Measure facet cardinality and add a guard or revision/filter-scoped cache where justified.

- [ ] Measure revision-aware counts/count-on-demand for lazy windows. Counts now
  restrict to the requested plan, combine anchor counting and correctly handle
  sparse positions, but still execute on each window. Do not cache by a timer
  or by a token that costs more than the aggregate itself.
- [ ] Bound visible-row ID lists, filter arrays and serialized job payloads;
  return stable 413/422 errors and record rejections. **RC-6 scope note:** export
  `rowIds` is deliberately NOT capped (owner decision) and filter `values` /
  search strings stay uncapped pending owner approval — only the legacy
  full-plan read received a resource guard. See `docs/LIMITS.md`.

- [ ] Complete atomic KPPK multi-cell batch writes/paste; a serialized frontend
  queue alone does not give an all-or-nothing backend transaction. Complete
  per-cell revision/read integration and multi-account proof of stale-edit,
  undo, reconnect and scope-change behavior.

- [ ] Provide a concurrent large-index upgrade procedure, progress/invalid-index
  checks and rollback guidance. Never rewrite an applied migration.

## P1 — observability and operations

- [ ] Aggregate metrics correctly across API workers and child processes; a
  process-local registry scraped through a load-balanced endpoint is incomplete.
  Export child RSS/CPU/DB/phase data through the supervisor or dedicated scrape.
- [ ] Add queue wait/oldest-job/heartbeat-age and stuck-import alerts, detailed
  import phases, outbox depth/oldest-event/publish-failure/delivery-latency metrics,
  and disk sampling for IMPORT_DIR as well as export/log directories.
- [ ] Configure off-host backups and central-stack scraping. Confirm RTO and PITR requirements (`docs/RUNBOOKS.md`).

- [ ] Verify a successful scheduled nightly run. The workflow is deployed:
  the [December 9 scheduled run](https://github.com/XIIIMICT/ReportCollector/actions/runs/48354868861) failed.
  A clean dependency baseline and owner approval are required before making
  `pip-audit` and `bun audit` blocking. Confirm the failure notification route
  and seven-day artifact retention with the maintainer (`docs/WORKFLOW.md`).
- [ ] Add production target discovery, distinct environment labels, route
  p95/p99 recording rules and calibrated saturation, memory/CPU, restart-loop
  alerts. Restrict /metrics to the monitoring network in the deployment.
- [ ] Verify single-error alert delivery to the operator mailbox after deployment
  and monitor notification failures. The immediate HTTP rule is now loaded
  locally; SMTP delivery was last explicitly verified on 2026-10-27.
- [ ] Load-test WS fan-out/reconnect across processes/replicas, choose room/member
  admission limits, and measure inbound authorization latency. Application
  message limits do not prevent ASGI from materializing a frame; configure and
  verify transport/proxy limits too. Current member gauges sum by section, not
  individual room size; keep IDs out of metric labels. **Partial evidence (2026-11-27):**
  the native-k6 suite in `load/` measured join/lease/edit/presence/undo/reconnect
  paths on the disposable CI stand — `docs/LOAD-BASELINE.md`. SCALED-DOWN runs
  reached 200 clients in one room (6106–6218 presence updates/s) and 50-client
  churn (hello p99 2.67 s at N=50/30 s); the P1-3 after-change presence run is
  in `docs/PRESENCE-FANOUT.md`. The 300-client target is NOT certified:
  an N=500 attempt failed with 12 local-login HTTP 500 errors. Multi-replica,
  proxy and admission-limit work remains open.
- [ ] Add operational runbooks for stuck jobs, DB pool/locks, Valkey failure,
  disk pressure, API/worker restart and failed migrations. Calibrate file/Loki
  retention and sample successful high-volume logs; retain errors and request IDs.

## P2 — frontend performance and maintainability

- [ ] Remove the now-unused `getRenovationPlan` compatibility wrapper (and its
  `RenovationPlan` type) from `front/src/shared/api/renovation-plan-api.ts` once
  external full-`GET /plan` clients are confirmed absent. The app reads only
  paged windows; the backend now refuses plans above the 5000-row budget with
  `PLAN_FULL_READ_TOO_LARGE` (see `docs/LIMITS.md`).
- [ ] Continue extracting remaining shared grid lifecycle/selection/clipboard/
  remote-overlay orchestration around the existing RevoGrid adapter. Adapter,
  filter, export and focus primitives already exist; preserve the renovation
  grid's distinct source/header/summary behavior.
- [ ] Replace repeated full-row snapshots/facet scans with revisioned/indexed
  structures; replace remote-map JSON fingerprints with stable collaboration
  revisions. Benchmark realistic row counts and 1k/10k remote cell markers.
  - [ ] **Frontend audit 2026-12-05 — two findings left open deliberately.**
    Both are RevoGrid collaboration hot paths. They were NOT changed in this
    audit pass: the fixes need a prepared running stack (`KEYCLOAK_ENABLED=false`)
    plus RevoGrid-invariant tests/fixtures, and no performance gain may be
    claimed without the reproducible paired profiling in
    `docs/FRONTEND-AUDIT.md` §11. Leave them deferred until that harness is
    available.
    - **Scoped-load fingerprint:** `renovationGridScopeKey`
      (`front/src/features/renovation/renovation-workspace-view.ts`) serialises
      the plan/asset/filters/sorting into a JSON string; `loadTreeBranch` in
      `renovation-workspace.tsx` compares it by identity via `scopeKeyRef` to
      discard stale chunks. A stable collaboration revision would replace the
      fingerprint, but the latter requires a backend revision signal that does
      not exist yet. Existing coverage: `renovation-workspace-view.test.ts`
      asserts only that the key changes with each scope dimension — it does not
      cover stale-chunk discarding. Any change must preserve chunk-0 reload on
      scope switches and in-flight response rejection.
    - **Live echo-guard / room identity:** the collaboration path that decides
      whether an incoming cell change is this client's own echo. This is a keyed
      RevoGrid hot path under the maintainer landmine
      (`docs/FRONTEND-REFACTOR.md`, “Keyed hot paths”); it must not be touched
      without RevoGrid-invariant tests/fixtures and the browser harness.

- [ ] Coalesce header-funnel geometry through one observer/RAF scheduling path.
- [ ] Reconcile acknowledged dictionary edits locally instead of refetching the
  entire dictionary after every write.

- [ ] Keep multi-account Keycloak collaboration and browser-only grid contracts
  in the CI browser gate; the `ui-keycloak` project remains unstarted by CI.

- [ ] **Stateful grid decomposition (owner decision, 2026-11-28).** Small
  extractions may proceed under the smoke gate: unit tests, lint, typecheck,
  format, full smoke on the seeded isolated production stack and Chrome checks
  for selection, Escape, sort priority and console errors. Preserve callback
  identity, hook dependencies and RevoGrid event order. Data loading,
  collaboration, commit/undo, dialogs and imperative selection/scroll remain
  coupled. Broader lifecycle changes need the browser coverage listed below.
- [ ] **Animation timing tokens (deferred).** The
  consolidated reduced-motion block is in place; the ~15 ad-hoc durations and
  easings in `front/src/app/styles/*.css` were intentionally not tokenized.
  Consolidate only together with a before/after visual check.
- [ ] Revisit domain router/journal boilerplate only when stable contracts expose
  a shared seam. Preserve project-local memberships, grants and undo scopes;
  do not replace differing project policies with generic CRUD.

## Explicit product deferrals

- «Логистика»: the main «Ставки» table is in place; «Продукт» became the
  «Номенклатурная группа» reference into `dict.product_groups` and the USD rate
  now comes from `raw.planning_currency_rates` (only months with a rate are
  selectable). Both route points are still read-only placeholders that stay NULL.
  The «%» deviation
  is temporarily the same rub difference as «руб. без НДС» (the division arrives
  with the real formula). Undoing a
  transport-type change restores the transport but not the vehicle type the
  change had cleared (the dependent clear is not journaled). The `dict`
  schema is external and must never be written by this application.
- The «Заблокирован» ROLE drives every project: «Логистика», «Сырьё», «КППК»
  and «Ремонт» edit a membership role and the access bit is derived from it
  (renovation's blocked value lives in `r_project_role`, migration 0038). An
  asset worker without grants is equivalent to blocked everywhere.
- Caching the «Логистика» dictionaries: they are read on every rates request and
  every cell validation, but the tables are tiny (tens of rows) and the five
  reads are cheap; a Valkey cache would add TTL staleness for a few
  milliseconds, and the corporate `dict` is written by another system (no
  invalidation hook). Revisit only if the dictionaries grow or a profile shows
  them in the hot path.
- Old/new version comparison and change highlighting, including the currently
  unbounded full-plan diff. Use bounded SQL pages or a job before re-enabling it.
- Further local Argon2/password-fallback work; Keycloak is the normal login path.

## Deferred — owner decisions, infrastructure and future work

These items are NOT part of the completed implementation phases. Each needs its
own decision, infrastructure work or owner gate; they are recorded here instead
of in a separate brief.

- [ ] **Keep the modular monolith** — do not split into microservices or adopt a
  new service architecture without explicit owner approval. Separate job workers
  are tracked above and do not change this decision.

- [ ] **S3-compatible object storage** — replace local import/export artifact
  storage with a durable shared object store; design migration, lifecycle,
  credentials and recovery separately (current storage stays local/shared-FS).
- [ ] **Export artifact lifecycle** — retention, cleanup, quota/disk-growth
  handling and behavior above the XLSX format ceiling; needs an owner-approved
  retention/product policy.
- [ ] **Multi-process worker topology** — separate API, import/export/query
  workers and outbox dispatch from the API lifespan; needs coordinated
  deployment/infrastructure changes.
- [ ] **Infrastructure and deployment review** — NGINX limits/timeouts, Compose
  networks/ports, health/readiness wiring, Docker TLS trust, deployment topology
  and storage mounts. **Q9 open item (2026-11-25):** no trusted corporate CA
  bundle is available for the build stages, so `uv sync --allow-insecure-host`
  and `NODE_TLS_REJECT_UNAUTHORIZED=0` stay as documented deviations in both
  ReportCollector and DocMasker; replace them with `NODE_EXTRA_CA_CERTS` /
  system trust store when the CA is provided (host runs already use
  `UV_SYSTEM_CERTS=1` and `NODE_OPTIONS=--use-system-ca`).
- [ ] **Deep sorted pagination** — sorted windows still use SQL
  `OFFSET`: 3.2–3.8 s at a 150k offset on the 261k-row live plan. A covering
  index `(plan_id, lower(col), col, position, id)` measured 0.8–1.4 s and a
  0.11 s head without changing the API/UI; the owner chose to keep current write
  cost. Cursor navigation would change the grid's infinite-scroll + go-to-№
  contract. Measurements in docs/ARCHITECTURE.md.
- [ ] **Stream the Next upload proxy** — the route handler buffers
  multipart into one `Buffer`; re-streaming `request.body` into undici lost the
  parts in the Next dev runtime, and Next 16.4.5 documents only response
  streaming. Options: direct-to-backend upload with signed identity headers,
  proxy termination in the central nginx stack, or a chunked upload API. Do not
  add a fragile forward without verifying the full payload on the real runtime.
- [ ] **Monitoring and alerting** — metrics exposure, per-process scraping,
  queue-age/worker/DB metrics, alert design, operational dashboards.
- [ ] **Production runbooks and disaster recovery** — backup/restore validation
  is now implemented and exercised locally (procedure and alert
  response in `docs/RUNBOOKS.md`). Still open: off-host destination and its
  lifecycle, agreed RTO/RPO, PITR, and failure procedures for disk-full,
  object-store, Valkey and DB outage.
- [ ] **Security/logging review** — PII in authentication/application logs,
  retention, redaction and access policy with the organization.
- [ ] **Load/stress certification** — representative large files/dataset,
  concurrent users, multiple replicas, worker crashes, dependency failures,
  performance percentiles, capacity/SLO definition. **Not certified.** The
  2026-11-27 SCALED-DOWN k6 baseline (`docs/LOAD-BASELINE.md`) provides measured
  percentiles for five collaboration workloads on the disposable CI stand;
  all capacity inputs remain ASSUMPTIONS (`docs/LOAD-PROFILES.md`). Open: 300
  concurrent clients, distributed rooms, multiple replicas, proxy/TLS path,
  Argon2 login bursts (N=500 failed), worker crashes and dependency failures.
- [ ] **Full archive-to-archive plan diff** — currently not connected to a
  user-facing workflow; revisit when product scope requires it.
- [ ] Optional: push terminal import state over WebSocket. Polling remains authoritative.

- [ ] **Keycloak/application session policy (owner review)** — the 400-day
  `rc_session` lifetime is a demo configuration, not a production security policy;
  production must use the organization's session limits. The contradictory
  «12 hours» comment in `.env.example` should be corrected without changing auth
  behavior; record the production decision with the owner.
- [ ] **Renovation field type anomalies (owner decision)** — the semantic
  columns from migration 0041 `adjustment_work_volume_unit` (was `col_083`,
  «Ед. изм.») is typed numeric, `subcontract_contract_date` (was `col_198`,
  «Дата») is text, `subcontract_contract_number` (was `col_199`, «Номер») is date.
  Migration 0041 preserved these types deliberately; ask before any type/data
  conversion and document how existing values would be interpreted.
- [ ] **Export inline/background threshold (product decision)** — the switch uses
  row count only (`INLINE_EXPORT_MAX_ROWS = 5000`); wide plans with modest row
  counts may still be expensive. Present options including selected column count
  and estimated cell/value size; agree any latency target with the owner.
- [ ] **Remaining import/lease edge cases after Gate A** — the form block and Undo
  clearing are in place, but stale cell leases and staged version finalization
  during an import remain open; trace them and decide whether a product policy is
  needed (`docs/DATA-JOBS.md`).
- [ ] Defer stateful extraction of DataGrid selection, clipboard, header geometry
  and sorting/filtering, RenovationGrid controllers, ColumnFilterPopover,
  SmartSelect and workspace lifecycles until the browser coverage below is
  available. Extract one lifecycle per branch, preserving callback identity
  and memo dependencies.

### Deferred browser-integration coverage (NOT implemented, NOT in CI)

The isolated CI smoke project exercises local auth on a seeded stand only.
**Neither item below is covered by CI, and pure-helper/unit tests are not a
substitute for either.** The `ui-keycloak` project is not started by CI.

- [ ] **(a) DataGrid / RenovationGrid integration coverage — DEFERRED (full
      scope).** Real-browser coverage of the stateful RevoGrid contracts, to be
      added before any further stateful decomposition is accepted:
      - **Visible vs source index mapping:** every index→row operation (paste
        `models`, cut, copy, presence selection keys, `canPasteRange`,
        shift-select, Ctrl+A) must use `getVisibleRows()` under sorting and
        filtering; assert values land on the visible row, never `rows[position]`.
      - **Sparse remote tree:** branch paging, expand/collapse, eviction and
        stale-response suppression — assert no ghost rows and no late response
        overwriting an evicted chunk.
      - **Row identity:** stable ids across sort/filter/reload, no id reuse
        after eviction, correct id→row resolution for patches.
      - **Unloaded paste rows:** a range spanning unloaded chunks must resolve
        and load those rows before writing; no phantom rows, no silent skips.
      - **Pinned rows:** read-only `::pinned` copies survive eviction and sort
        and stay excluded from clipboard/paste guards.
      - **Scroll restoration:** position/anchor survives edit, reload and
        scope/version switch.
      - **11-level header mapping:** grouped/funnel header cells resolve to the
        correct leaf columns and coordinates in both pinned and scrolling
        viewports.
      - **Lease/edit semantics:** single-cell `data` array vs range patch +
        `models`, busy-cell skip, lease TTL/renew, undo journaling and the
        page-lifetime `session_id`.
      - **Test infrastructure:** prepared full stack (Postgres + Valkey +
        deterministic seed), chromium, workers=1, representative 94k/306k-row
        plan windows, deterministic fixtures, local auth (no Keycloak needed
        for these flows).
      - **Acceptance:** large-plan e2e after every meaningful stage; no callback
        identity or memo-dependency regressions; no weakening of existing
        assertions; no runtime-performance claim without a reproducible
        measurement.
- [ ] **(b) Real Keycloak browser CI path — DEFERRED.** Requires an isolated
      IdP/realm and committed non-production configuration plus a runtime
      secret; no new corporate IdP is introduced by the current work. Scope:
      `KEYCLOAK_ENABLED=true` isolated stack, realm/client setup, credentials
      supplied through CI secrets, and browser assertions on the actual OIDC
      callback — redirect to the realm, callback with state/nonce, session
      cookie establishment, claims→user mapping (email, roles), callback
      failure handling and logout redirect. Acceptance: the `ui-keycloak`
      project runs in CI against the prepared realm without a corporate IdP,
      the callback assertions above pass, and no secret is committed. Not
      covered by CI today.

### External dictionary follow-ups for the source owner

- Confirm conversion coefficient bounds and direction, hierarchy cycle policy,
  soft-delete uniqueness, coordinate types, and polymorphic `mappings.standard_id`.
- Review route and allowed-unit query plans against production data before
  proposing index changes to the external schema owner.
- Verify legacy user email normalization before replacing case-insensitive
  domain lookups with equality. Substring search remains case-insensitive.
