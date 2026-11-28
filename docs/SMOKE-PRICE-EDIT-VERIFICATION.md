# B3 — smoke price-edit verification (CLOSED AS DONE)

Verification date: 2026-11-28. Maintainer decision: B3 is a known smoke failure to be
verified on current `dev` and closed with evidence, not reopened or re-investigated.
No code, test or config was changed; no commit was made.

## Scope and environment

- Repo: `D:\Work\ReportCollector`, branch `verify/smoke-price-edit`, HEAD `1406ed2`
  (`merge(docs): RC post-audit fixes into dev`), clean before and after verification.
- Fix already merged on this HEAD: `b3c2919` (`fix(front): restore price-edit undo after
  scalar PATCH response`), merged as `c39df43`.
- Isolated stand already running and untouched: `reportcollector-ci-front-1`
  (`127.0.0.1:16000->5000`), `reportcollector-ci-back-1` (`127.0.0.1:19000->8000`),
  `reportcollector-ci-postgres-1`, `reportcollector-ci-valkey-1`.
  Front/backend containers have `KEYCLOAK_ENABLED=false`.
- The served front image `rc-front:ci` was checked to contain the fix (`allowScalar`
  present in `/app/.next/static/chunks`), so the stand serves the current dev build.
- E2e environment exported in the shell (never stored in a repo file):
  `E2E_BASE_URL=http://127.0.0.1:16000`, `KEYCLOAK_ENABLED=false`,
  `E2E_TEST_PASSWORD` set to the documented isolated-stand fixture value for the
  reserved `user1@test.local` … `user4@test.local` accounts (contract:
  `front/e2e/helpers/test-users.ts`; fixture value used in prior stand runs is
  documented in `docs/LOAD-BASELINE.md`, `docs/PRESENCE-FANOUT.md`,
  `docs/LEASE-BATCHING.md`). No password literal appears in any spec or in this note.
- Repo retry policy used: `CI=1` → `retries: 2`, `workers: 1`, chromium
  (`front/playwright.config.ts`). No retry was actually needed.

## Root cause (already fixed, as recorded in `b3c2919`)

1. The hardened JSON boundary (`parseJsonPayload` / `readJsonBody` /
   `requestWrite` in `front/src/shared/api/api-error.ts`) rejected any non-object
   JSON body. `PATCH /api/raw-materials/prices` and `/movement` legitimately return
   the applied-cell count as a bare JSON integer, so `doCommit` took its error path,
   `canUndo` was never published and the «Отменить действие» button stayed disabled;
   the subsequent `POST /api/raw-materials/undo` was never issued.
2. A mount-time `GET /undo-state` read could resolve after a newer optimistic commit
   and overwrite the fresh counter (roll back to `canUndo=false`).

Fix: opt-in scalar parsing for the two grid PATCH callers
(`{ allowScalar: true }` in `front/src/shared/api/raw-materials.ts`), strict object
parsing unchanged everywhere else; monotonic undo epoch in
`front/src/features/raw-materials/raw-materials-workspace.tsx` plus `isCurrent()`
guard in `front/src/shared/ui/undo-counters.ts`. Unit regressions added in
`api-error.test.ts` and `undo-counters.test.ts`.

## Before — HISTORICAL evidence, not re-run now

- CI log posted by the maintainer: 3 failed attempts of the price-edit smoke case;
  «Отменить действие» stayed disabled and `page.waitForResponse` on
  `POST /api/raw-materials/undo` timed out. This is the historical failure being
  closed, not a current observation.
- Prior local reproduction on a pristine branch head (changes stashed, same price-edit
  test): **1 failed** — `docs/FRONTEND-REFACTOR.md:588,590-594`.
- Prior full smoke on that pristine build: **46 passed / 1 failed / 47 total**
  (`docs/FRONTEND-REFACTOR.md:587`; `docs/FRONTEND-AUDIT.md:101-103`).
- Fix commit `b3c2919` records the same root cause and reports targeted 3/3 with
  retries and full smoke 48/48 on the rebuilt isolated stand; see also
  `docs/FRONTEND-AUDIT.md:150-154` and commit `c39df43`.
- Re-running a parent revision is **BLOCKED**: it would require rebuilding/replacing
  the shared isolated CI stand front container at `127.0.0.1:16000`, which is used by
  other work. No parent revision was checked out or run.

## Current outcomes (re-run now on `1406ed2`)

| Command | Result |
|---|---|
| `bun run --cwd front test:e2e --project=smoke -g "production forms load and a price edit survives reload"` | **1 passed** (4.9 s), 1 worker, no retry |
| `bun run --cwd front test:e2e --project=smoke` | **48 passed** (2.0 m), 0 failed; target is test 39/48 |

The target exercised the full contract: successful `PATCH /api/raw-materials/prices`,
enabled undo, `POST /api/raw-materials/undo`, `POST /api/raw-materials/redo`, reload,
and the edited value still present. No failure or trace was captured because nothing
failed.

## Phase 0 baseline (same HEAD)

| Command | Result |
|---|---|
| `bun run --cwd front format:check` | pass, 313 files (260 ms) |
| `bun run --cwd front lint:check` | pass, 0 errors, **688 oxlint warnings**, stylelint clean |
| `bunx --no-install next typegen` (from `front/`) | types generated (typecheck prerequisite) |
| `bun run --cwd front typecheck` | pass, no type errors, 294 files |
| `bun run --cwd front test` | 765 pass / 0 fail / 2,221 `expect()` calls / 99 files |
| `bun run --cwd front test:coverage` | 765 pass; gate: 77.01% of 8,871 lines (6,832 hit) ≥ 65% floor |
| `bun run --cwd front build` | pass; compiled 2.0 s, TypeScript 884 ms, 4 static pages, 16 routes |
| `bun run --cwd front gen:openapi --check` | "Generated OpenAPI declarations are fresh" |
| `bunx --no-install playwright test --project=smoke --list` (from `front/`) | 48 tests in 10 files; guard found all 10 required spec basenames |
| `uv run --directory back --no-sync ruff check` | "All checks passed!" |
| `uv run --directory back --no-sync ruff format --check` | 255 files already formatted |
| `uv run --directory back --no-sync ty check` | "All checks passed!" |
| `uv run --directory back --no-sync pytest -q` (`TEST_COLLAB_BACKEND=memory`, `TEST_SCHEMA=rc_test`) | 827 passed, 17 skipped (510.85 s) |

Not reproduced: the CI combined-backend coverage gate (`coverage combine` over the
`memory` and `valkey` matrix legs, `--fail-under=80`). It needs a second store leg
against the shared Valkey and is not part of this frontend verification.

### Lint inventory (for B2)

688 warnings across 77 files, by rule:

| Count | Rule |
|---:|---|
| 336 | `react-perf(jsx-no-new-function-as-prop)` |
| 79 | `react-perf(jsx-no-new-object-as-prop)` |
| 43 | `react-perf(jsx-no-jsx-as-prop)` |
| 43 | `react-perf(jsx-no-new-array-as-prop)` |
| 41 | `react(exhaustive-effect-dependencies)` |
| 39 | `eslint(no-underscore-dangle)` |
| 33 | `eslint(no-shadow)` |
| 32 | `eslint(no-await-in-loop)` |
| 22 | `react-hooks(exhaustive-deps)` |
| 19 | `react(memo-dependencies)` |
| 1 | `react(no-object-type-as-default-prop)` |

Top files: `renovation-grid.tsx` (83), `data-grid.tsx` (76),
`plan-excel-import-modal.test.tsx` (53), `renovation-workspace.tsx` (45),
`kppk-workspace.tsx` (34), `column-filter-popover.tsx` (31),
`raw-materials-workspace.tsx` (29), `logistics-workspace.tsx` (23),
`smart-select.tsx` (18), `logistics-rates-section.tsx` (15). Full by-rule/by-file
inventory and raw output are in the verification session temp directory
(`front-lint-inventory.txt`, `front-lint.txt` under
`C:\Users\Scorpi-ON\AppData\Local\Temp\opencode\b3-verify\`).

## Closure

B3 is VERIFIED and CLOSED AS DONE on `dev` HEAD `1406ed2`: the historical failure is
documented above, the target passes on the current isolated stand, and the full smoke
suite is 48/48. No code, test, config or fixture was changed, no commit was created,
and no parent revision was re-run (BLOCKED as stated). No new defect was claimed.
