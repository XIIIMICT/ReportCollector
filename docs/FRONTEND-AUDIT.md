# Frontend audit & remediation — ReportCollector

## 1. Scope and environment

Environment: Bun 1.4.4, Node v26.13.1, Next 16.4.6, React/ReactDOM 19.3.1,
HeroUI 3.2.8, Tailwind 4.3.5, TypeScript 7.0.2, `@revolist/react-datagrid` /
`revogrid` 4.32.0, `rv-pro-trial` 3.0.18, Zod 4.6.7, Playwright 1.65.1.

Four verified defects were fixed: a dead Webpack-only bundle analyzer, two asymptotically
unsuitable grid hot paths, duplicated handwritten HTTP DTOs / unsafe error handling, and
incomplete reduced-motion coverage. No runtime dependency was added; one dead dev
dependency was removed. The current contracts live in `docs/ARCHITECTURE.md`,
`docs/ACCESSIBILITY.md` and `docs/FRONTEND-REFACTOR.md`; this document keeps the
verification measurements and design decisions.

## 2. Baseline and after measurements

Baseline route numbers and the Turbopack analyzer workflow —
`docs/FRONTEND-REFACTOR.md`, «Bundle reference». The older ~3,722.9 KB raw /
1,198.2 KB gzip across 37 chunks matches the current build within noise; it is a
reference, not a target.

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
| 1 | P2, tooling | `@next/bundle-analyzer@16.4.6` bails on `process.env.TURBOPACK`; `bun run analyze` printed "no report will be generated", no output produced. Installed Next 16.4.6 supports `next analyze` (alias `experimental-analyze`). | Dead wrapper/dependency removed; `analyze` script and the correct workflow are in `docs/FRONTEND-REFACTOR.md`. |
| 2 | P1, large-workspace scalability (STATIC) | `data-grid.tsx` row-header copy did `rows.find` per selected id: **O(S·N)**; `renovation-workspace.tsx` rescanned every row × ~217 fields per `cell:changed` frame: **O(W·F)**. | `rowsForSelectedIds` keyed map → **O(N+S)**; `remoteCellPatchesByRow` inverse index → **O(R+W)**, preserving line order, duplicates, patch order, pending replay and derivation. Current contract — `docs/FRONTEND-REFACTOR.md`, «Keyed hot paths». |
| 3 | P1, contract/maintainability | HTTP DTOs hand-copied across `raw-materials`, `kppk`, `logistics`, `renovation-*`, `table-export`; error paths turned failures into success-shaped empty data and could leak Pydantic `input`/`ctx`/`loc`. | Generated compile-time DTOs from `app.openapi()` with pinned dev-only `swagger-typescript-api@13.15.0` (`--no-client`), CI freshness gate; typed errors keep `detail`, status and `X-Request-ID`, fixed Russian messages. Canon — `docs/ARCHITECTURE.md`, «HTTP DTO contract». |
| 4 | P2, accessibility | Under `prefers-reduced-motion`, three app-owned selectors still had 0.22–0.267 s transitions and HeroUI overlay enter/exit keyframes still fired (`animationstart` captured). | Targeted `animation:none` for HeroUI popover/dropdown/tooltip/select/autocomplete keyframes plus app selectors; HeroUI modal/toast/field rules untouched. Canonical policy — `docs/ACCESSIBILITY.md`. |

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

## 5. Rejected alternatives (current decision record)

| Candidate | Decision | Evidence / current solution |
|---|---|---|
| Splitting the ~1.5 MiB async chunk | Reject | It is absent from all initial route JS lists; no measured initial-load gain. |
| `@next/bundle-analyzer` | Remove | Dead under Turbopack; `next analyze` is the installed-version analyzer. |
| Web Worker for grid transforms | Reject | The paired real-browser run in §11 shows overlapping ranges and no resolvable main-thread gain from the indexed paths; transfer/copy cost stays unproven. |
| Zustand / Redux Toolkit / RxJS / TanStack Query / Framer Motion / RHF / virtualization / microfrontends | Reject | No measured cross-tree state, caching, stream or animation problem the current React/HeroUI/RevoGrid model cannot solve. |
| Blanket memoization | Reject | React Compiler is enabled; explicit memo only where a semantic/perf benefit is demonstrated. |
| Timing-token consolidation | Defer | No visual regression harness; prior refactor deliberately deferred it. |
| Regenerate WS protocol from a schema | Defer | No WS paths in `app.openapi()`; a typed discriminated union is maintained and contract-tested. |

New dependency in this audit: **none at runtime**. Dev-only `swagger-typescript-api@13.15.0`
has no TypeScript peer and brings its own nested TS 6.0.3 — no unsafe override or second
toolchain; it matches the pattern already proven in DocMasker.

## 6. Validation

All canonical checks were green at merge (`format:check`, `lint:check` with
pre-existing warnings, `typecheck`, `test`, `build`, `gen:openapi --check`,
backend `ruff`/`ty`/tests, `prek run --all-files`, actionlint); the exact commands
are in `docs/WORKFLOW.md`, «Quality». The CI freshness gate was proved negative
by tampering with the generated declaration and observing exit 1. Targeted
grid/collab E2E (17/17) and the paired 94k browser run are recorded in §11; the
price-edit smoke failure is resolved in §9.

## 7. Implementation notes

Generated DTOs replaced hand-copied interfaces and two repeated grid scans became
small tested helpers; no two-line wrappers, generic hooks, `utils.ts` dumping
ground or cross-repository package was added. Tests cover the pure algorithms
(copy/paste index, remote patch inversion), API error parsing and
reduced-motion/keyboard behavior. Analyzer snapshots and traces stay outside Git.

## 8. Remaining work / limitations

- The paired 94k-row browser run in §11 does not support a speedup claim for the
  two indexing fixes (overlapping ranges; GC not forced).
- 300/500-client presence, target-hardware profiling and visual regression for
  timing tokens remain open; keyboard and focus assertions are not proof of full
  accessibility. Automated axe scans and manual keyboard/focus review are the
  agreed coverage (`docs/ACCESSIBILITY.md`); screen-reader verification is OUT
  OF SCOPE by maintainer decision (2026-11-28) — do not claim a screen-reader audit.
- Remaining oxlint warnings are NOT uniformly compiler-deferred: see the rule/reason
  classification in `docs/FRONTEND-REFACTOR.md` §B2. Lint policy was not weakened.

### Conditional work — explicit status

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

## 9. Price-edit smoke: root cause and current contract

The hardened JSON boundary (`parseJsonPayload` / `readJsonBody` / `requestWrite`) rejects
non-object JSON bodies by default. `PATCH /api/raw-materials/prices` and `/movement`
legitimately answer with the applied-cell count as a **bare JSON integer**, so the old
client took its error path, never published `canUndo`, and never issued
`POST /api/raw-materials/undo`. Separately, a slow mount-time `GET /undo-state` read could
resolve after a newer optimistic commit and overwrite the fresh counter. The two grid
PATCH callers now pass `{ allowScalar: true }` and the workspace uses a monotonic undo
epoch with an `isCurrent()` guard; strict object parsing stays unchanged everywhere else.
The full smoke suite is green on current `dev` (48/48 at resolution); no test was skipped
or loosened. The boundary rule is recorded in `front/AGENTS.md`, and the generator's
synthetic-placeholder export contract in `docs/ARCHITECTURE.md`, «HTTP DTO contract».

## 10. Cross-project conventions

Current RC/DocMasker conventions and intentional differences —
`docs/FRONTEND-REFACTOR.md`, «Cross-project conventions». No runtime dependency
was added in either repo.

## 11. Large-workspace fixture and real-browser profiling

The disposable fixture, harness, discovery gate, cleanup guard and paired
before/after runs are implemented and executed. No performance improvement is
claimed: the paired numbers overlap.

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
