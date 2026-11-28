# Frontend audit & remediation — ReportCollector (2026-11-27)

## 1. Executive summary

Audited commit `f53ea9cf78bc6a1c8cd56b5123fec45bd8039de1`; final local `dev` =
`8e5fdb7`. Environment: Bun 1.4.4, Node v26.13.1, Next 16.4.6, React/ReactDOM 19.3.1,
HeroUI 3.2.8, Tailwind 4.3.5, TypeScript 7.0.2, `@revolist/react-datagrid` /
`revogrid` 4.32.0, `rv-pro-trial` 3.0.18, Zod 4.6.7, Playwright 1.65.1. Task branches
merged `--no-ff`; nothing pushed.

Four verified defects were fixed: a dead Webpack-only bundle analyzer, two asymptotically
unsuitable grid hot paths, duplicated handwritten HTTP DTOs / unsafe error handling, and
incomplete reduced-motion coverage. No runtime dependency was added; one dead dev
dependency was removed. All canonical checks pass; 17/17 targeted grid/collab E2E passed
on the available stand.

## 2. Baseline and after measurements

Baseline: `docs/FRONTEND-AUDIT-BASELINE.md` (`deb3465`), captured with `next analyze`
(Turbopack analyzer in installed Next 16.4.6). Historical ~3,722.9 KB raw / 1,198.2 KB
gzip across 37 chunks was confirmed to match the current build within noise; it is not a
target.

| Measure (MEASURED) | Baseline | After |
|---|---:|---:|
| `/` JS | 646,795 B raw / 198,859 B gzip | unchanged |
| `/[project]` JS | 795,529 B raw / 247,329 B gzip | unchanged |
| All 37 JS chunks | 3,813,115 B raw / 1,215,001 B gzip | unchanged |
| Largest chunk | 1,533,708 B raw / 509,377 B gzip, **async** | unchanged |
| Route CSS | 545,123 B raw / 56,152 B gzip | unchanged except motion rules |
| Unit tests | 735 pass | **763 pass** |
| Build | 16 routes, 4 static pages | 16 routes, 4 static pages |
| E2E discovery | 44 tests / 10 specs | 47 tests / 10 specs |
| Typed HTTP DTO source | hand-copy | generated `openapi.d.ts`, CI freshness |

No bundle improvement is claimed: the two largest chunks are async and absent from every
route's initial JS list, so splitting them would not improve initial navigation. The
verified wins are algorithmic, contract and accessibility correctness.

## 3. Verified findings (severity / impact)

| # | Severity | Finding & evidence | Fix |
|---|---|---|---|
| 1 | P2, tooling | `@next/bundle-analyzer@16.4.6` bails on `process.env.TURBOPACK`; `bun run analyze` printed "no report will be generated", no output produced. Installed Next 16.4.6 supports `next analyze` (alias `experimental-analyze`). | Removed dead wrapper/dependency via `bun install`, added `analyze` script, documented the correct workflow (`8d65f24`). |
| 2 | P1, large-workspace scalability (STATIC) | `data-grid.tsx` row-header copy did `rows.find` per selected id: **O(S·N)**; `renovation-workspace.tsx` rescanned every row × ~217 fields per `cell:changed` frame: **O(W·F)**. | `rowsForSelectedIds` keyed map → **O(N+S)**; `remoteCellPatchesByRow` inverse index → **O(R+W)**, preserving line order, duplicates, patch order, pending replay and derivation (`0cac7fd`). |
| 3 | P1, contract/maintainability | HTTP DTOs hand-copied across `raw-materials`, `kppk`, `logistics`, `renovation-*`, `table-export`; error paths turned failures into success-shaped empty data and could leak Pydantic `input`/`ctx`/`loc`. | Generated compile-time DTOs from `app.openapi()` with pinned dev-only `swagger-typescript-api@13.15.0` (`--no-client`), CI freshness gate; typed errors keep `detail`, status and `X-Request-ID`, fixed Russian messages (`6725167`). |
| 4 | P2, accessibility | Under `prefers-reduced-motion`, three app-owned selectors still had 0.22–0.267 s transitions and HeroUI overlay enter/exit keyframes still fired (`animationstart` captured). | Targeted `animation:none` for HeroUI popover/dropdown/tooltip/select/autocomplete keyframes plus app selectors; HeroUI modal/toast/field rules untouched (`8e5fdb7`). |

Not changed after verification: `HoverDropdown` has no polling interval (pointermove → one
RAF → one cancellable 250 ms timeout with generation guard and full cleanup); the 683
oxlint warnings are mostly React-Compiler-deferred `react-perf` suggestions, not failures;
the largest chunks are async, so no eager-split was justified.

## 4. Implemented changes and design rationale

- **Analyzer**: one documented command (`bun run analyze`) producing a snapshot plus
  `graph.jsonl`; generated output gitignored. `bun install --frozen-lockfile` re-verified.
- **Grid**: smallest correct indexing at the existing lifecycle boundary; RevoGrid callback
  identity, event order, refs, imperative handles, selection restoration, undo/rollback,
  paste ordering and collaboration seq/delta/lease semantics were preserved. No generic
  grid framework and no unification of `data-grid.tsx` with `renovation-grid.tsx`.
- **API/errors**: deterministic in-process `back/src/openapi_export.py`; generated types
  are compile-time only, not runtime validation. WS/collab discriminated unions and
  UI-only types remain handwritten. Proxies forward `X-Request-ID` and return typed
  502/499 JSON; no PII/telemetry echoes.
- **Motion**: only reduced-motion rules changed; no global `will-change`, no timing-token
  consolidation, no animation library. Grid resize cost (26–31 layouts per header-pin
  toggle) is essential, so no decorative transform swap was made.

## 5. Rejected alternatives (Phase 7 decision record)

| Candidate | Decision | Evidence / current solution |
|---|---|---|
| Splitting the ~1.5 MiB async chunk | Reject | It is absent from all initial route JS lists; no measured initial-load gain. |
| `@next/bundle-analyzer` | Remove | Dead under Turbopack; `next analyze` is the installed-version analyzer. |
| Web Worker for grid transforms | Reject | The 94k fixture is no longer BLOCKED: the paired real-browser run in §11 shows overlapping ranges and no resolvable main-thread gain from the indexed paths; transfer/copy cost stays unproven. |
| Zustand / Redux Toolkit / RxJS / TanStack Query / Framer Motion / RHF / virtualization / microfrontends | Reject | No measured cross-tree state, caching, stream or animation problem the current React/HeroUI/RevoGrid model cannot solve. |
| Blanket memoization | Reject | React Compiler is enabled; explicit memo only where a semantic/perf benefit is demonstrated. |
| Timing-token consolidation | Defer | No visual regression harness; prior refactor deliberately deferred it. |
| Regenerate WS protocol from a schema | Defer | No WS paths in `app.openapi()`; a typed discriminated union is maintained and contract-tested. |

New dependency in this audit: **none at runtime**. Dev-only `swagger-typescript-api@13.15.0`
has no TypeScript peer and brings its own nested TS 6.0.3 — no unsafe override or second
toolchain; it matches the pattern already proven in DocMasker.

## 6. Validation (exact commands and outcomes)

- `bun run --cwd front format:check` — 312 files, pass.
- `bun run --cwd front lint:check` — 0 errors (688 pre-existing warnings at the audit baseline;
  current triage count and classification in `docs/FRONTEND-REFACTOR.md` §B2), stylelint clean.
- `bun run --cwd front typecheck` — no errors in 293 files.
- `bun run --cwd front test` — **763 pass / 0 fail**, 2,212 `expect()` calls, 98 files.
- `bun run --cwd front build` — compiled 668 ms, TS 486 ms, 4 static pages, 16 routes.
- `bun run --cwd front gen:openapi --check` — fresh; tampering exited 1, regeneration restored.
- Backend `ruff check`, `ruff format --check`, `ty check`, `test_openapi_export.py` — pass.
- `prek run --all-files` — all hooks passed at every merge.
- Actionlint via pinned `rhysd/actionlint:1.7.7` — exit 0.
- `bunx --no-install playwright test --project=smoke --list` — 47 tests / 10 specs.
- Targeted grid/collab E2E on `E2E_BASE_URL=http://127.0.0.1:16000` with the reserved
  `.test` identity: `clipboard.spec.ts`, `collab.spec.ts`, `workspace-panels.spec.ts` —
  **17 passed / 0 failed** in 57.1 s.
- Full smoke on a branch build: 46 passed / 1 failed. `production forms load and a price
  edit survives reload` fails **identically on the pristine branch head** (verified by
  stashing changes and rebuilding) — pre-existing, unrelated, not modified.

## 7. Phase 6/8 notes

Deduplication: generated DTOs replaced hand-copied interfaces; two repeated grid scans
became small tested helpers. No two-line wrappers, generic hooks, `utils.ts` dumping
ground or cross-repository package. Tests added for pure algorithms (copy/paste index,
remote patch inversion), API error parsing (malformed bodies, wrong content type, abort,
correlation id), and reduced-motion/keyboard/focus behavior. Analyzer snapshots and traces
are local artifacts, not committed.

## 8. Remaining work / limitations

- The historical ~94k-row fixture gap listed here was closed on 2026-11-28 by a
  separate disposable fixture/harness; see §11 below. The measurements there are
  from real Chromium on an isolated stand and still do not support a speedup
  claim for the two indexing fixes.
- The historical smoke failure (`price edit survives reload`) is CLOSED AS DONE: root cause
  and current/baseline evidence in `docs/SMOKE-PRICE-EDIT-VERIFICATION.md`.
- 300/500-client presence, production-image stacks, target-hardware profiling, axe scan,
  manual WCAG review and visual regression for timing tokens were not performed; keyboard
  and focus assertions are not proof of full accessibility.
  **2026-11-28 update:** the axe scan and manual keyboard/focus review were subsequently
  completed for ReportCollector (C1/C2); see `docs/ACCESSIBILITY.md`. Screen-reader
  verification is OUT OF SCOPE by maintainer decision (2026-11-28); automated axe scans
  and manual keyboard/focus review are the agreed coverage. Do not claim a screen-reader
  audit. The other (performance/infrastructure) items in this bullet remain open.
- Remaining oxlint warnings are NOT uniformly compiler-deferred: see the rule/reason
  classification in `docs/FRONTEND-REFACTOR.md` §B2. Lint policy was not weakened.

### Conditional phases — explicit status

- **1.2 Server/Client boundaries:** reviewed. Static layout/metadata/config stay in Server
  Components; the grid/collaboration islands are interactive by definition. No server
  module was found in a client graph and no boundary move was justified by evidence — no
  change.
- **2.3 Stateful decomposition of `renovation-grid.tsx` / `renovation-workspace.tsx`:**
  DEFERRED. The two verified hot paths were fixed with pure, tested helpers; extracting
  the remaining stateful controllers would move RevoGrid callback/ref/ownership contracts
  with no measured payoff, and the full integration suite for those contracts is itself a
  documented deferral. Revisit only with a prepared large-workspace fixture.
- **4.2 TypeScript expressiveness:** no unsafe `any`/blanket assertions were found in the
  audited hot paths; the two generated-DTO and error-contract changes use the existing
  discriminated unions and `satisfies`-style exact typing. No type gymnastics added.

## 9. Post-audit fixes (maintainer feedback / CI)

- Header support control was invisible on the isolated CI stand because
  `infra/compose.ci.yaml` had no `SUPPORT_MAIL`; added a clearly synthetic fixture and an
  E2E visibility guard (`d6fa6a2`).
- `gen:openapi --check` failed in CI: importing `app` constructs `Settings`, which
  required PostgreSQL/AUTH env. The export entrypoint now injects synthetic placeholders
  before import (never overrides real values, no connection) with a clean-cwd test
  (`33671c9`).
- Full smoke was red: the hardened JSON parser rejected the legitimate scalar count
  returned by price/movement PATCHes, so `undoCount` never incremented, and a slow
  mount-time `/undo-state` read could roll back a newer commit. Added opt-in scalar
  parsing for those two callers and a monotonic undo epoch; full smoke 48/48
  (`c39df43`). No test was skipped or loosened.

## 10. Cross-project comparison (ReportCollector vs DocMasker)

- **Intentionally different:** RC is a RevoGrid + WebSocket collaboration app with URL-
  backed filters and per-grid persisted view settings; DM is a client-side DOCX masking
  workflow with generation-private staging hosts and preview-only marks. Do not unify
  their state models or grid/DOCX processing.
- **Already consistent:** Next 16.4.6 / React 19.3.1 / HeroUI 3.2.8 / TS 7.0.2; React
  Compiler with no blanket memoization; Turbopack `next analyze`; generated OpenAPI DTOs
  that are compile-time only; no runtime SDK; fail-closed validation of untrusted data.
- **Meaningful inconsistency worth a separate task:** RC's remaining oxlint warnings
  (classified in `docs/FRONTEND-REFACTOR.md` §B2) vs DM's clean lint; different coverage
  gates (RC 80% combined backend / DM 80% backend + 65% frontend are intentional).
- **Dependencies:** no runtime library was added in either repo; RC removed a dead
  Webpack-only analyzer; both keep `swagger-typescript-api` as a pinned dev-only generator
  with a CI freshness check.
- **Deferred jointly:** target-hardware memory drills, axe/manual WCAG validation,
  visual regression for timing tokens. RC's large-fixture browser profiling is now
  recorded in §11; it produced no measured speedup claim.

## 11. B1 — large-workspace fixture and real-browser profiling (2026-11-28)

Status: **DONE (2026-11-28)** — fixture, harness, discovery gate, cleanup guard
and paired before/after runs are implemented and executed. No performance
improvement is claimed: the paired numbers overlap. Final item status and the
cross-project comparison are indexed in §12 below; the measurements in this
section are unchanged.

### 11.1 Data-loading model (STATIC + browser-verified)

The ~94k figure is the **total server-side plan scope**, not a client window.
`GET /api/renovation/plan/rows` returns a paged window; RevoGrid Pro's
`InfinityScrollPlugin` holds a sparse source of `total` slots and materializes
chunks (`chunkSize 100`, `bufferSize 400`). The harness verified **100–200
materialized rows** at offsets 1 / 25 000 / 50 000 / 93 900 while the API
reported `total = 94 000`. No fixture or test ever puts all 94k rows into the
DOM.

### 11.2 Disposable fixture

`back/src/scripts/seed_large_plan_fixture.py` (`apply` / `verify` / `remove`):

- explicit gate: `RC_LARGE_PLAN_FIXTURE=1`, `RC_LARGE_PLAN_PASSWORD` (>=8),
  `KEYCLOAK_ENABLED=false`, schema matching `rc_perf[a-z0-9_]*`, loopback DB
  host and `rc_ci` / `rc_perf*` database only;
- creates **one dedicated schema**, writes a marker table in the same owned
  transaction and refuses to replace/drop a schema without that marker; no ordinary seed,
  `just seed`, compose startup or production path imports it;
- deterministic synthetic rows: 94 000 positions, 17 assets (16 with rows, one
  asset-less draft), five reference catalogs, ~960 codes containing `<NULL>`,
  ~913 reversed-date rows, ~446 malformed defect numbers, sparse null fields,
  boolean and numeric distributions. No production data is read.

Reproduce on a disposable stand (passwords are placeholders, never committed):

```powershell
$env:RC_LARGE_PLAN_FIXTURE='1'; $env:RC_LARGE_PLAN_PASSWORD='<synthetic>'
$env:POSTGRES_PASSWORD='<disposable-db-password>'; $env:POSTGRES_HOST='127.0.0.1'
$env:POSTGRES_PORT='16433'; $env:POSTGRES_DB='rc_perf'; $env:POSTGRES_SCHEMA='rc_perf_b1'
uv run --directory back python -m src.scripts.seed_large_plan_fixture apply --schema rc_perf_b1 --target-rows 94000
uv run --directory back python -m src.scripts.seed_large_plan_fixture verify --schema rc_perf_b1 --min-rows 90000
```

`verify` is the discovery gate: it exits non-zero unless the marker exists and
the working plan has >= `--min-rows` rows plus >=10 assets. Backend guard/shape
tests: `back/tests/test_large_plan_fixture.py` (9 tests).

### 11.3 Browser harness

`front/e2e/perf/large-plan.spec.ts` + `front/playwright.perf.config.ts`; the
smoke config excludes `**/perf/**`, so CI discovery is unchanged (53 tests / 10
specs, including other agents' concurrent axe cases). Command:

```powershell
$env:E2E_BASE_URL='http://127.0.0.1:15100'; $env:E2E_TEST_PASSWORD='<synthetic>'
$env:RC_PERF_MIN_ROWS='90000'; $env:RC_PERF_RUNS='5'; $env:RC_PERF_COLLAB_REPS='3'
$env:RC_PERF_ARTIFACT_DIR='<OS temp, outside Git>'
bunx --no-install playwright test --config=playwright.perf.config.ts
```

It drives the real Next production image, real `/api/renovation/*` endpoints,
real local login and the real collaboration socket. Barriers are observable
(row presence in `getVisibleSource`, `setrange` label, response predicates,
`waitForFunction`); there is no `waitForTimeout` proof. Instrumentation:
`PerformanceObserver` (long tasks, event timings), a minimal React DevTools
commit hook (commit **counts/timestamps**, not per-fiber durations), RAF frame
deltas and CDP `Performance.getMetrics` heap. Collab batches are SYNTHETIC WS
frames injected through the routed real socket, measured to a verified source
value; the latency includes Playwright IPC. Environment: Windows 11, Chromium
129.0.6668.29, Playwright 1.65.1, Intel Core Ultra 9 285H / 32 GiB RAM,
production build, 1600x1000 viewport, `n=5` navigation/heap samples and `n=3`
collab samples; raw JSON stayed in OS temp.

### 11.4 Measurements (MEASURED on SYNTHETIC data; median [min–max])

| Measure | `8d65f24` (before grid indexing fixes) | `071bb15` (after) |
|---|---:|---:|
| Cold DCL, ms | 79 [65–91] | 71 [53–89] |
| Cold nav response → first loaded row, ms | 583 [549–701] | 538 [500–735] |
| Warm nav response → first loaded row, ms | 565 [521–610] | 565 [528–582] |
| JS/CSS before DCL, encoded B | — | 304,092 [196,203–304,092] |
| JS/CSS after DCL (async workspace chunks), encoded B | — | 912,137 [912,137–1,020,026] |
| Scroll RAF median, ms (offsets 1 / 25k / 50k / 93.9k) | 16.7 / 16.7 / 16.7 / 16.7 | 16.65 / 16.7 / 16.7 / 16.7 |
| Collab 1k values → observable, ms (n=3) | 762 [257–1,090] | 813 [533–1,128] |
| Collab 10k values → observable, ms (n=3) | 8,529 [4,832–14,771] | 8,903 [8,258–9,466] |
| Heap after 5 nav/teardown cycles, median B | 79,296,540 | 41,036,292 |

`/[project]` initial route assets from `next internal static-routes-info` are
unchanged: 13 JS files / 795,529 B and 2 CSS files / 545,604 B; the largest
async chunk remains `2ovz35xvilt3m.js` (508,852 B encoded in the browser). No
chunk was split and no bundle improvement is claimed.

Browser assertions passed for selection (`setrange` label), single-cell edit
(reload-independent API read), cell copy (clipboard sentinel replaced), single
and 2-cell paste (PATCH body + applied value), 1k/10k remote application, and
fixture discovery. **Row-header copy is not supported in the plan grid** — its
`copySelection` builds TSV from the cell range only; `rowsForSelectedIds` is
implemented in the raw-materials grid (67 assets / 134 movements), so that
helper could not be exercised at 94k in the browser. Its unit/property tests
were preserved. The `rowsForSelectedIds` and `remoteCellPatchesByRow` unit tests
remain green (front `767 pass`).

`next analyze` kept its Turbopack workflow (`bun run analyze`); the graph and
all raw reports are outside Git.

### 11.5 Interpretation and limits

- The two indexed hot paths are real algorithmic improvements, but this
  end-to-end harness cannot resolve them: collab latency is dominated by 10k
  individually routed WS frames plus Playwright IPC, and the overlapping ranges
  above are **not** evidence of a regression or a gain.
- Heap medians differ by ~38 MB but GC was not forced and the pattern is not
  monotonic; no leak or improvement is claimed.
- React commit counts and event durations are instrumentation counts, not
  Profiler self-time or a full INP attribution.
- The parent build was a detached worktree at `8d65f24` in a **separate**
  compose project (`15101/19101`, Valkey DB 15) against the same disposable DB
  schema; the shared CI/dev stands were never modified. Neither stand was
  pushed or merged.
- Fixture cleanup was verified on the after-only stand: `remove --schema
  rc_perf_b1` succeeded and left zero schemas matching that name; a second
  `remove` on an unmarked schema and `verify` after removal both refused to
  proceed. `apply` refuses to replace or drop a schema without its marker.

## 12. Follow-up remediation 2026-11-28 — FINAL status

Index only: the dated evidence above and in each item's owning doc is not
replaced or restated here.

| Item | Final status | Durable evidence | Owner / next action |
|---|---|---|---|
| B1 — large fixture + real-browser profiling | **DONE** (no speedup claimed) | `b9fed49` (merged `656950f`); paired before/after table and limits in §11 | Frontend perf: target-host drill only; overlapping ranges and unforced GC forbid a gain or leak claim. |
| B2 — oxlint triage | **DONE with residual** | `66dd5b8` (merged `071bb15`); rule/reason classification in `docs/FRONTEND-REFACTOR.md` §B2 | Frontend: 175 `react-perf` findings in React Compiler 1.0 `try`/`finally` bailout functions are real debt, not deferred; restructure only with RevoGrid-invariant tests. No global disable, no mass memo. |
| B3 — known smoke failure | **DONE** | `docs/SMOKE-PRICE-EDIT-VERIFICATION.md`; fix merged as `c39df43`; targeted 1/1 and full 48/48 on current dev | Ops: parent re-run BLOCKED on the shared stand; retry only on a disposable stand. |
| C1/C2 — accessibility | **DONE**; screen-reader verification OUT OF SCOPE by maintainer decision (2026-11-28) | `85d6e6d` (merged `ed953db`); `docs/ACCESSIBILITY.md` §5 (FINAL FULL SMOKE 53 passed / 0 failed, `EXIT=0`) | Automated axe scans and manual keyboard/focus review are the agreed coverage; do not claim a screen-reader audit. |
| A1–A4 — DocMasker (sibling repo) | A1/A2/A4 **CLOSED**, A3 **DEFERRED** | Sibling `docs/TODO.md` §§A1/A2/A4, `docs/DOCX_SUPPORT.md`, `docs/PERFORMANCE.md`, `docs/ACCESSIBILITY.md` | DM maintainers: A3 job/sessionStorage validation revisits after A1/A2/C1 by maintainer decision; details stay in that repo. |

B2 count reconciliation: 688 warnings at the audit baseline → 636 at merge
`071bb15` → **642 on current `dev` (`ed953db`), 0 errors**; the +6 come from the
C1/C2 axe scan code. Every remaining warning stays classified in
`docs/FRONTEND-REFACTOR.md` §B2; lint policy was not weakened.

### Cross-project comparison (RC vs DM, verified 2026-11-28)

- **Shared conventions:** Next 16.4.6 / React 19.3.1 / HeroUI 3.2.8 / Tailwind
  4.3.5 / TypeScript 7.0.2; React Compiler; `next analyze` Turbopack analyzer;
  generated OpenAPI HTTP DTOs used as compile-time contracts only via pinned
  dev-only `swagger-typescript-api@13.15.0`; dev-only
  `@axe-core/playwright@4.14.1` for WCAG scans; smoke discovery guards;
  format/lint/typecheck/test/build scripts.
- **Intentional differences:** RC is a RevoGrid + WebSocket collaboration
  workspace; DM is a client DOCX preview / ZIP workflow. Do not unify their
  state models or components.
- **Dependencies in this round:** dev-only axe in both repos; **no runtime
  dependency added anywhere**; no framework, state, animation or microfrontend
  package introduced.
- **Explicitly deferred / blocked:** DM A3 job/sessionStorage validation
  (maintainer decision, revisit after A1/A2/C1); RC's 175 `react-perf` findings
  in compiler-bailout functions; target-host drills; off-host backup copies;
  live migrations. Screen-reader verification is OUT OF SCOPE by maintainer
  decision (2026-11-28); automated axe scans and manual keyboard/focus review
  are the agreed coverage. Do not claim a screen-reader audit.
