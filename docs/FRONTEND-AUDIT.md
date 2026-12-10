# Frontend audit & remediation — ReportCollector

Current frontend decisions and bundle baselines are in `docs/FRONTEND-REFACTOR.md`,
accessibility coverage in `docs/ACCESSIBILITY.md`, and open work in `docs/TODO.md`.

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

## 11. Large-workspace fixture and real-browser profiling

The disposable fixture, harness, discovery gate, cleanup guard and paired
before/after runs are implemented and executed. No performance improvement is
claimed: the paired numbers overlap.

### 11.1 Data-loading model at measurement time

These runs used Infinity Scroll. For the current remote tree, see `docs/GRID.md`.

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
