# Frontend refactor — current reference

Scope: `front/` only; DocMasker is owned by another agent. Inline measurements
below are retained reference baselines used for comparison. Completed stage
narratives and commit lists stay in Git history; open work is in `docs/TODO.md`.

## Analyzer (current workflow)

`bun run analyze` uses the Turbopack analyzer shipped with the installed Next
16.4.6: `next analyze --output --snapshot reportcollector` writes a named
snapshot and UI files to `.next/diagnostics/analyze`, then
`next analyze export --snapshot reportcollector` streams the graph as JSON Lines
to `.next/diagnostics/analyze/graph.jsonl`. Run `next analyze` without
`--output` to browse a saved snapshot interactively. Output lives under
`.next/`, which `front/.gitignore` excludes — no analyzer artifact is committed.

The former `ANALYZE=true next build` + `@next/bundle-analyzer` setup was removed:
the plugin bails on `process.env.TURBOPACK` and produced no report for the real
build. No runtime dependency was added.

## Bundle reference (comparison baseline)

Route-level client assets from `next internal static-routes-info --json --files`
on the canonical build; gzip computed with .NET `GZipStream(Optimal)`, so a
different compressor shifts the gzip column slightly. These are reference
numbers, not targets.

| Route | JS files | JS raw (KiB) | JS gzip (KiB) | CSS raw (KiB) | CSS gzip (KiB) |
|---|---:|---:|---:|---:|---:|
| `/` | 11 | 631.8 | 194.2 | 532.3 | 54.8 |
| `/_not-found` | 11 | 631.8 | 194.2 | 532.3 | 54.8 |
| `/[project]` (workspace) | 13 | **776.9** | **241.5** | 532.3 | 54.8 |
| `/blocked` | 12 | 636.0 | 195.5 | 532.3 | 54.8 |
| 12 `/api/*` routes | 0 | 0 | 0 | 0 | 0 |

Aggregate emitted client JS: **3,723.7 KiB raw / 1,186.5 KiB gzip** across 37
chunks. The older 3,722.9 KiB / 1,198.2 KiB figure matches the raw total within
noise; the ~11.7 KiB gzip gap is a compressor difference, not a regression. The
two largest chunks (1,497.8 / 655.3 KiB raw) are async workspace/grid chunks,
not initial-route payload. `12rjs38kcanz9.css` (363,722 B raw / 53,599 B gzip)
is the RevoGrid Pro trial stylesheet loaded with grid sections, outside the
base route CSS list. No bundle improvement is claimed.

## Current structure decisions

- **CSS split.** `globals.css` is the App Router entry point only:
  `@import "tailwindcss";`, `@import "@heroui/styles";`, then 11 imports from
  `./styles/` in this exact cascade order (contiguous slices of the former
  monolith; no selector or declaration was reordered):
  1. `01-theme-and-base.css` — tokens, reset, `html` / `body`
  2. `02-app-shell-and-header.css` — shell, header, brand, profile, support link
  3. `03-workspace-and-toolbar.css` — workspace, toolbar, tabs, grid viewport
  4. `04-dialogs-and-view-strip.css` — row/record/import dialogs, view strip, alerts
  5. `05-form-status-and-footer.css` — status badge/tooltip, footer, collapse controls
  6. `06-action-bar-fullscreen-and-misc.css` — action bar, expandable buttons, fullscreen, profile modal
  7. `07-grid-common.css` — shared RevoGrid shell, cells, headers, editors
  8. `08-renovation-grid.css` — plan grid, overlay header, dictionaries
  9. `09-responsive-and-grid-controls.css` — `<lg` block, grid editors, `sm` logo block
  10. `10-header-filters-and-overlays.css` — funnel, hidden columns, filter popovers, go-to
  11. `11-reduced-motion.css` — consolidated reduced-motion policy, imported **last**

  The five pre-existing `prefers-reduced-motion` blocks stay at their original
  positions inside their owning partials — hoisting them into the final partial
  would change which rule wins. The policy and the targeted HeroUI v3.2.8
  overlay opt-out are documented in `docs/ACCESSIBILITY.md` and
  `front/AGENTS.md` landmine 14. Duration/easing token consolidation is
  intentionally deferred (`docs/TODO.md`); no visual-regression comparison exists.
- **Tailwind boundary.** HeroUI 3.2.8 hard-requires Tailwind 4. Recurring
  semantic UI uses plain CSS classes on theme variables; one-off layout and
  HeroUI slot overrides use utilities inline; one pattern = one vocabulary.
  The former `--breakpoint-sm/md` overrides were removed (HeroUI uses literal
  media queries); the export dialog uses unconditional `max-w-[420px]`.
- **Zustand / external store: not needed.** Panel filters stay URL-backed per
  tab, grid filters (including their search drafts) and sorting stay scoped by
  project and section in localStorage, transient state stays local, and RevoGrid
  owns its interaction state. The add-row draft is the one shared working state:
  `shared/grid/draft-row-store.ts` is a tiny in-memory Map keyed by
  project/section/scope so a tab switch or keyed remount cannot drop it, but a
  page reload starts clean. No measured cross-tree state or rerender problem
  exists.
- **Duplication policy.** Shared grid primitives exist (clipboard I/O, neutral
  contracts/constants/types, skipped-cell reasons, edit decisions, selection
  naming, formatters/descriptors/cell rendering, scroll restore, scope notices,
  grid stats). Domain-specific paths stay explicit; two-line idioms are not
  wrapped in hooks. Contracts — `docs/GRID.md`. The DataGrid clipboard
  lifecycle (build/copy/cut/paste) now lives in `use-grid-clipboard.ts`, and the
  capture-phase keyboard shortcuts in `use-grid-keyboard.ts`, and the global
  copy/paste/range/focus/outside-pointer wiring in `use-grid-global-events.ts`,
  and the selection-state cluster in `use-grid-selection-state.ts` (the React
  state stays in the component), the sorting helpers in `use-grid-sorting.ts`,
  and the pre-edit guards in `use-grid-edit-guards.ts` (`afterEdit` remains in the
  component because it needs the module-local translate helpers). The pure
  overlay geometry readers/identity guards live in `grid-geometry.ts` and are
  unit-tested; the measurement callbacks still own the DOM/state writes. No
  dependency list or effect registration order in `data-grid.tsx` changed. See
  `docs/TODO.md` §5.2/5.3 for the owner-approved smoke gate used for these slices.
- **HTTP DTOs and typed errors** are canonical in `docs/ARCHITECTURE.md`
  («API», «Errors»). Generated DTOs are compile-time only; the strict JSON
  boundary and `X-Request-ID` contract live there, not in this file.
- **Motion.** The grid header-pin resize is an essential layout change (26–31
  layouts per toggle); it was kept rather than swapped for a transform, which
  would leave the grid short or overlap live rows. No global `will-change`.

## Keyed hot paths

Current contract (static complexity map; every index→row operation uses
`getVisibleRows()` / `rowsByIndex` under sorting and filtering):

| Operation | Owner | Input size | Complexity now | Rationale |
|---|---|---|---|---|
| Single-cell / range edit extraction | `grid-edit.ts`, `renovation-grid-edits.ts` | patch cells `P` | `O(P)` time/space | already keyed; unchanged |
| Paste / cut range build | `data-grid.tsx`, `renovation-grid.tsx`, `grid-clipboard.ts` | buffer `B`, target `H×W` | `O(B + H·W)` | no JSON round-trip in paste |
| Row-header copy | `grid-clipboard.ts::rowsForSelectedIds` | selected `S`, source `N` | `O(N + S)` (was `O(S·N)` `rows.find`) | first row for duplicate ids; TSV order unchanged |
| Selection / presence publication | `data-grid.tsx`, `renovation-grid.tsx` | `N`, `S`, columns `C` | `O(N + S·C)` | debounced, bounded by visible rows |
| Sort / filter / facets | `data-grid.tsx`, `column-filter-facets.ts` | source rows `N` | one `O(N)` pass; plan facets server-side | unchanged |
| Remote cell apply (`cell:changed`) | `renovation-workspace-view.ts::remoteCellPatchesByRow` | loaded `W`, fields `F≈217`, values `R` | `O(R + W)` (was `O(W·F)` per frame) | group received keys, resolve via loaded-row mirror; patch order and pending replay preserved |

No callback identity, memo dependency, RevoGrid event ordering, imperative
handle, selection restore, undo/rollback, paste ordering, collaboration
seq/delta/lease or keyboard contract changed. The paired 94k-row browser run
against the grid-indexing change and its parent produced overlapping ranges, so
no runtime speedup is claimed — `docs/FRONTEND-AUDIT.md` §11.

Rejected without measurement: memoizing already single-pass helpers, a Web
Worker for paste normalization, a generic grid framework, a global store,
unifying the two grids, inverting the raw-materials grid mirror (67/134 rows in
the only fixture), rewriting rare-input `find`s.

## B2 — lint warning triage

`bun run --cwd front lint:check` is green with warnings (0 errors; re-run the
command for today's snapshot). Five stale
`eslint-disable-next-line react-hooks/exhaustive-deps` comments were hard React
Compiler bailouts; removing them and fixing genuine missing dependencies made
`row-go-to-filter.tsx` compile fully. The three large components still bail on
`try`/`finally`, which compiler 1.0.0 does not lower, so their `react-perf`
warnings are **debt, not deferred**. The verdict was verified by running
`babel-plugin-react-compiler@1.0.0` over the warning files with a
`CompileSuccess`/`CompileError` logger and joining warnings to skip ranges —
instrumentation, not a benchmark.

| Rule | Count at triage | Reason / verdict |
|---|---:|---|
| `react-perf(jsx-no-new-function-as-prop)` | 336 | 96 test, 45 DOM, 67 compiler-memoized (deferred), 128 bailout debt |
| `react-perf(jsx-no-new-object-as-prop)` | 79 | 28 test, 24 DOM, 8 deferred, 19 bailout debt |
| `react-perf(jsx-no-jsx-as-prop)` | 43 | 5 test, 24 deferred, 14 bailout debt |
| `react-perf(jsx-no-new-array-as-prop)` | 43 | 14 test, 15 deferred, 14 bailout debt |
| `react(exhaustive-effect-dependencies)` | 37 | mostly perf hints / stable-value false positives; genuine missing deps fixed |
| `eslint(no-shadow)` | 33 | inner aliases mirror the outer concept; no captured value |
| `eslint(no-await-in-loop)` | 32 | sequential writes, server validation order, deterministic browser steps |
| `react-hooks(exhaustive-deps)` | 19 | stable adapter/setters and documented field-level deps |
| `react(memo-dependencies)` | 14 | field-level deps and stable refs; whole objects would recreate columns |

Still needing work: the **175 `react-perf` findings inside compiler-bailout
functions** (the two grids and the renovation/raw-materials workspaces).
Fixing them means restructuring async composition roots, which would move
RevoGrid callback identities and event ordering; do it only with
RevoGrid-invariant tests, no global disable and no mass `memo`. Intentional or
deferred: test-harness findings, DOM intrinsic attributes and compiler-generated
cache guards. The only narrow exception is the extended `no-underscore-dangle`
allow list in `front/oxlint.config.ts`; lint policy was not weakened.

### `try`/`finally` bailout inventory (source of truth)

React Compiler 1.0.0 does not lower `try`/`finally`; every component/hook
containing one bails out as a whole, so its `react-perf` warnings are debt.
The four files below are the complete set. The compiler verdict is static
instrumentation (`CompileSuccess`/`CompileError` + skip ranges), not a
benchmark; removing these does not by itself prove a speed-up.

| File | Hook / function | What the `try` guards |
|---|---|---|
| `front/src/features/renovation/renovation-workspace.tsx` | `useCallback` that opens a scope (`~528`) | head read / scope probe, release of the held lease |
| same | scope `loadRows` `useCallback` (`~684`) | paged row fetch, release of the requested scope lease |
| same | `doCommit` `useCallback` (`~1275`) | `updateRenovationCells`, `setIsMutationPending(false)` in `finally` |
| same | commit `useCallback` (`~1299`) | serialize on `pendingCommitRef`, clear it in `finally` |
| same | reload effect async IIFE (`~1386`) | `getLoadedRows`, `cancelled` guard |
| same | `deleteSelectedRow` (`~1463`), `addRow` (`~1479`), `runSubmit` (`~1495`), `runApprove` (`~1522`) | mutations, `setIsMutationPending(false)` in `finally` |
| `front/src/features/raw-materials/raw-materials-workspace.tsx` | commit `async function` (`~742`) | serialize on `pendingCommitRef`, clear it in `finally` |
| same | `doCommit` (`~751`), placeholder create (`~791`), `deleteRecords` (`~872`), `replaceRecord` (`~893`), `runApprove` (`~1027`), `loadSnapshotView` (`~1092`) | mutations / snapshot load, pending-flag reset in `finally` |
| `front/src/shared/grid/data-grid.tsx` | commit-listener async IIFE (`~1664`) | placeholder patch commit, release of acquired cell leases in `finally` |
| `front/src/features/renovation/renovation-grid.tsx` | `pinPlanRow` `useCallback` (`~1509`) | source-store read, release keys |
| same | row-patch effect IIFE (`~1929`), two scroll-retry IIFEs (`~2031`, `~2162`) | source-store / scroll operations, release keys |
| same | commit-listener async IIFE (`~2562`) | `onCommit`, release of acquired cell leases in `finally` |
| same | remote-lock tooltip IIFE (`~3918`) | DOM attribute read, lock state reset |

A future refactor must keep the `finally` release semantics (leases, pending
flags, `pendingCommitRef` chaining). Keeping the guarded body in a hook or a
nested function of the component does **not** restore compilation: the `try`
still lives in the React function. Moving `try`/`finally` into a plain async
helper in a non-React module and `await`ing it from the hook does restore
compilation — a Babel probe with `babel-plugin-react-compiler@1.0.0` compiled a
component with such a helper while leaving the same `try` inside a `useCallback`
body untouched. That shape changes callback identity/ordering, so it needs
RevoGrid-invariant tests. The table is a point-in-time `rg` snapshot, not a
generated lint rule; re-run `rg -n 'try \{|finally \{'` over the four files
before relying on the line numbers.

## Cross-project conventions (RC vs DocMasker)

Shared: Next 16.4.6 / React 19.3.1 / HeroUI 3.2.8 / Tailwind 4.3.5 /
TypeScript 7.0.2, React Compiler, `next analyze` on Turbopack, generated
OpenAPI DTOs used as compile-time contracts only (pinned dev-only
`swagger-typescript-api@13.15.0`), dev-only `@axe-core/playwright` for WCAG
scans, smoke discovery guards, format/lint/typecheck/test/build scripts.
Intentional difference: RC is a RevoGrid + WebSocket collaboration workspace,
DM a client-side DOCX preview/ZIP workflow — do not unify their state models or
components. No runtime dependency was added in either repo; DM's A3
job/sessionStorage validation is deferred in that repo.
