# Workflow (environment, quality, tests)

## Environment

Both the full seeder and `seed_kppk.seed_administrators` ensure active KPPK
administrator memberships for `evtushenko.sn@ruschem.ru` and
`lavrova.mg@ruschem.ru`. The operation is idempotent, keeps existing identities
and other projects' roles/grants unchanged, and does not invent Lavrova's full
name (Keycloak supplies it on first login). Updating the seeder does not apply
it to a running database: do not run the full/schema-recreating seed or the
KPPK source-copy seed without approval.

Use **Bun 1.4.5**, **Python 3.15.2** and **Node 26** (26.13.1 current) for the
production frontend runtime; CI pins Bun and Python exactly. Local and CI
PostgreSQL are **disposable PostgreSQL 19** stands. A major-version change needs
a NEW PGDATA volume plus dump/restore (or `pg_upgrade`), never an in-place image
tag swap; no production database was upgraded in the dependency wave — see
`docs/RUNBOOKS.md`, «Scope and decision».

1. Copy the config: `cp .env.example .env` (root — single source). To run the front on the host additionally `cp .env.example front/.env.local`.
2. Dependencies: `just deps` (`uv sync --directory back` + `bun install --cwd front`).
3. DB and services: `just db-stand` (postgres+valkey), Keycloak if needed — `just auth-stand`.
4. Migrations: `just migrate` (legacy host path, needs `uv`) or `just migrate-docker` (operator path — one-off container from the same prod image; see «Containerized production migrations» below). The migration connection runs with `lock_timeout=30s` (`back/migrations/env.py`) — if the app holds a lock (classic idle-in-transaction pool connection), the migration aborts with "canceling statement due to lock timeout" after 30s instead of hanging forever. On prod prefer running migrations with the app stopped/idle. Seed: `just seed` (**recreates the schema!** only with consent, never on prod). `alembic_version.version_num` is `TEXT` (migration `0020_alembic_version_text`) — Alembic's default is `VARCHAR(32)`, and a longer revision id used to fail the whole upgrade on the closing bookkeeping `UPDATE` (`value too long for type character varying(32)`) *after* the schema change had already run. Keep revision ids descriptive; there is no length limit now.
- Seeding «Ремонт» writes the static master data (assets, users, reference
  catalogs) and a **small deterministic demo plan of 4 rows** — no workbooks are
  parsed. `just seed-renovation` (`--renovation`) truncates and rebuilds those
  tables; `just seed` / `--data-only` (the latter used by CI) keep the same path.
  Real plan data arrives ONLY through the production Excel import endpoint; the
  obsolete `just seed-renovation-plan` / `--renovation-plan` workbook re-import
  has been removed, together with its «@»-invented catalog options and legacy
  header/value typo exceptions. The real importer is strict and independent of
  the seeder. Run host seeds with `POSTGRES_HOST=127.0.0.1` — the `.env` value
  is for host runs; compose uses `POSTGRES_HOST_DOCKER=postgres` (service
   name) and binds the host port `5432` to `127.0.0.1` only.
- The «КППК» copies come from the corporate source tables (`raw.kppk_*`). That
  **original data is not in the repository** — it ships as SQL dumps the operator
  loads into the database; the seeder only reads the tables. The seeder's own
  inputs live in `back/src/kppk/data/`: `source_schema.sql` (the structure),
  `demo_source_rows.sql` (a minimal set used **only** when the source tables are
  absent — 13 ДЗО, 137 products, one period and one row per form, enough for a
  CI/demo install to work end to end) and `product_matrix.sql` (the product × ДЗО
  pairs with their «Заполняемый акциз» flags — the one input the dumps never
  carried; it replaced «Матрица продуктов.xlsx»). `just seed-kppk`
  (`uv run --directory back -m src.scripts.seed_kppk`) creates the missing `raw`
  schema and source tables (**never** `dict` — that belongs to another project),
  restores any missing `rc.kppk_*` application tables
  from the current SQLModel metadata (the market dictionary included, then
  topped up to «РФ»/«ДЗ»/«БЗ»), then re-copies the source tables
  (truncate + re-insert, one transaction) and rebuilds «Продуктовые позиции» from
  the matrix — products missing in the source dictionary are created without a
  `product_num` under an `@`-prefixed name, ДЗО/products are matched by exact
  display name. The realization copies resolve that text into
  `product_id`/`market_id` uuids on the way in. A source row naming a product
  the dictionary lacks is **not** a failure: the seeder creates that product
  without a `product_num` under an `@`-prefixed name — the same convention the
  matrix uses — and the row resolves to it (prod needed this for «Абсорбент
  А-2», «Абсорбент Л», «Абсорбент очищенный», which `raw.kppk_d_product_seq`
  never carried). The match accepts the plain name OR its `@` form, so a re-run
  finds the product it created. A missing ДЗО, period or market still **fails**
  the seed (no silent skip) — there the value cannot be invented. The error
  names the failing dictionary and up to three offending source values
  (`market: 3. Примеры: market — «Казахстан»`), counted per dictionary
  so one missing product is never reported as a missing market. To get the same
  breakdown **before** re-running the seed, use the read-only
  `uv run --directory back python -m src.scripts.diagnose_kppk_seed`: it prints
  the dictionary sizes and, per source and per dictionary (period / ДЗО / product
  / market), how many rows fail and which values are absent (products the seed
  would auto-create are not flagged). It is deliberately
  **self-contained** — it imports nothing from `seed_kppk`, so this one file can
  be dropped onto an installation whose seeder predates this error and run as-is.
  A restored schema is diagnosed the same way, since `raw.*` may hold rows the
  recreated dictionaries do not know.
  **Text values are normalized on the way in** by `normalize_text`
  (`src/kppk/constants.py`): the value is trimmed, every run of whitespace —
  doubled spaces, tabs, line breaks, the non-breaking space — collapses to one
  ordinary space, and **`;` folds into `,`**. The semicolon rule exists because
  the dictionaries and the fact dumps spell the SAME product differently:
  `raw.kppk_d_product_seq` has «Прочая продукция (некондиция, восстановленные,
  РКО)» while `raw.kppk_f_realization` says «(некондиция; восстановленные; РКО)» —
  a punctuation-only difference that used to abort the copy with «неизвестный
  продукт». The DICTIONARIES are keyed by name and the source copy is
  matched to them by name, so an untrimmed value would silently become a second
  product; the same rule runs in SQL while copying (`_normalized_sql` in the
  seeder) and in Python for the matrix and for every dictionary cell a user
  saves. The two forms are kept in step by a test
  (`test_normalized_sql_matches_python_normalization`) — changing one without the
  other silently breaks the copy.
  **The seed REBUILDS the EMPTY period rows** for every
  month from September 2023 to December of the next year: it inserts one row per
  (ДЗО × product of the matrix × market) and per (ДЗО × product) with every figure
  NULL — the form exists to be filled. It does **not** truncate: a row that
  carries a figure is real data (copied from the source, or entered by a user)
  and is preserved. The two are told apart by their key — a period row whose
  (ДЗО, month, product[, market]) matches a row holding data belongs to it;
  everything else is scaffolding and is rebuilt, so a product dropped from the
  matrix cannot leave a stale EMPTY row behind. A preserved row keeps its
  figures and no duplicate scaffolding row is created beside it. (This used to be
  a plain `TRUNCATE`, which silently discarded every source figure — the
  «Реализация» form looked empty for every period.) The costs are re-derived
  from the fresh realization rows afterwards. All of it
  happens in the seed transaction; the counters are printed with the rest
  (`periods_created` etc.). It touches no other project; the `kppk` project row
  and its user links come from `just seed` / self-provisioning, so a fresh install
  runs `just seed` → `just seed-kppk`. Dictionary edits — the editable unique «№»
  included — are reconciled from the source on the next run. The **market column
  order is «РФ», «БЗ», «ДЗ»** (`MARKET_CODES`): it is not alphabetical and not by
  `created_at` — all three markets are inserted in one transaction, so they share
  a timestamp and `created_at` ordering degrades to `БЗ, ДЗ, РФ`. A market code
  outside the tuple sorts last by code.
- Missing КППК application tables are recreated in `POSTGRES_SCHEMA` before any
  truncation, including `kppk_cost` and `kppk_org_products`; the counter is
  `copy_tables_created`. Existing tables are not altered: this recovery is not a
  migration substitute. UUID organization references, calendar months, added
  buyout/cost fields, defaults, indexes and constraints come from the current
  application models, not `CREATE TABLE LIKE raw.*`. Existing source tables are
  read as-is; SQL dumps are used only for missing sources. Use the КППК-only seed
  to reload these copies; never run the full seed to recover them.
5. Start the proxy **before** the app: `just proxy-stand` (80 → 308 https, 443 terminates TLS; for the dev profile set `NGINX_UPSTREAM_HOST=front-dev` / `NGINX_BACKEND_HOST=back-dev` in `.env`). Front is published on `FRONT_PORT` and back on loopback `BACKEND_PORT`; the TLS browser entry remains nginx, `AUTH_APP_ORIGIN` must be the proxy origin (local default `https://127.0.0.1`), and `COLLAB_WS_PUBLIC_URL` stays empty. Then run `just dev` (compose + hot-reload) or on the host `just back` / `just front`. Full per-port decision table — `docs/ARCHITECTURE.md`, «Published-port contract».

About `POSTGRES_HOST`: on the server it's the real DB address (not localhost); `just migrate` uses whatever is in `.env`. In the compose network containers use `POSTGRES_HOST_DOCKER` — default `postgres` (service name), an explicit address only for an external DB.

**Valkey in the dev stack:** `compose.yaml` overrides `VALKEY_URL=redis://valkey:6379/0` for `back-dev` (the compose service on the same network); the prod profile now does the same by default, with `VALKEY_URL_DOCKER` as the explicit override for an external server. Valkey has **no host publication** — don't point any container at `host.docker.internal` (Docker Desktop's VM loopback times out under load with `valkey.exceptions.TimeoutError` and breaks collab presence/locks). Host-side Valkey checks use the isolated CI stand's `127.0.0.1:16379/15`, never DB 0.

**Postgres in the dev stack:** `compose.yaml` likewise pins `POSTGRES_HOST=postgres` for both app profiles (prod and dev). The `rc-postgres` container is on both `rc-net` and `rc-net-dev`, so the service name resolves inside the dev network, like `valkey`. The `.env` value stays `localhost`/`host.docker.internal` for **host** runs (`just back`/`just front`, seeds, tests); inside a container `localhost` is the container itself — the symptom is `/health` 200 but every DB-backed request (e.g. `GET /api/me`) returns **500** with `ConnectionRefusedError: [Errno 111]`. After changing this, recreate the container (`docker compose --profile dev up -d back-dev`).

### Containerized production migrations (`just migrate-docker`)

`back/Dockerfile` copies `migrations/` and `alembic.ini` into the **existing
`prod` target** — no separate `migrate` target/tag and no second image to pull.
The one-off container therefore runs the byte-identical image (same `src/` and
`.venv/`) as the deployed app. `dev` stays lean; CI/nightly smoke builds `prod`.

`python -m migrations.upgrade` is unchanged: it always goes to `head` (including
0042 and 0043), keeps the wrapper's pruning/stamping and the 30 s lock guard.
There is **no stop-at-0041 mode and no automatic row deletion**. The read-only
duplicate audit (`src.scripts.audit_plan_work_code_duplicates`) runs from the
same image; cleaning live duplicates stays a reviewed maintainer data change
(`docs/DATA-JOBS.md`).

`just migrate-docker` runs the host-side `check_docker_target migrate` gate,
then `src.scripts.migration_preflight` inside the one-off container, then the
upgrade. Both compose files are `compose.yaml -f infra/compose.migrate.yaml`;
the override only adds the host-gateway entry; the recipes rebuild the prod
image from the current tree (no image version parameter). The preflight
prints host/port/schema (never a password) and **refuses** the local compose
`postgres` service unless `ALLOW_LOCAL_DB=1`; set `POSTGRES_HOST_DOCKER` to the
external DB address for prod. `just migrate-docker-current` prints
`alembic current` behind the same gate and preflight. The host-based
`just migrate` remains for developers (legacy, host deps).

`just seed-docker*` mirrors this contract with **hard gates**: `ALLOW_SEED=1`
for every seed, `ALLOW_DESTRUCTIVE_SEED=1` additionally for the separate
`...-renovation` / `...-kppk` / `...-reset` recipes, and `ALLOW_LOCAL_DB=1` for
local targets. The safe recipes (`...-data`, `...-dev-dict`, `...-logistics`,
`...-current`) are idempotent; `--reset` reaches `DROP SCHEMA ... CASCADE` and
is never exposed through a safe recipe. Seeds do not need host `uv`. Operator
procedure (pin, gates, idempotency, what each seed writes, dependencies and
rollback) — `docs/RUNBOOKS.md`, «Containerized migration» and «Containerized
seeds».

### FastAPI request-parsing contract (current)

The app uses plain Granian + nginx `/api` proxying, direct `payload: XRequest`
body models and two `UploadFile` `.xlsb`/`.xlsx` endpoints; there are no
`Form(...)` fields, form models, OAuth2 forms, `root_path`/`openapi_prefix`
usages or `**extra` keywords on path/query/header parameters. This is the shape
that was checked against the breaking request-parsing changes in FastAPI
0.143 → 0.162; no code change was needed, and none of the new features applies
yet. Re-check the contract on every FastAPI upgrade or if the request shape
changes. The signed `X-ReportCollector-*` headers report their HTTP names in
validation errors, and an uploaded file is read once (`await file.read()`)
rather than re-read.

## Quality (what we check before delivery)

### Renovation table names

The application uses `r_plans`, `r_plan_rows` and `r_reference_values`; old
`renovation_*` tables are gone. Deploy backend and migration together (stop
workers, back up, `just migrate`, restart, reload tabs — canonical cell keys
changed). An installation still on the old names fails renovation reads with
`UndefinedTableError: r_plans`. Do not reseed to resolve it; a genuinely old
database cannot be adopted after 0041 and must be rebuilt from a current release
(«New database versus existing database» below).

| Side | Lint | Format | Typecheck | Tests |
|---|---|---|---|---|
| back | `uv run --directory back ruff check --fix` | `uv run --directory back ruff format` | `uv run --directory back ty check` | `uv run --directory back pytest -q` |
| front | `bun run --cwd front lint` (oxlint --fix + stylelint --fix) | `bun run --cwd front format` (oxfmt) | `bun run --cwd front typecheck` (tsc --noEmit) | `bun run --cwd front test` (bun test, happy-dom) |
| e2e | — | — | — | `bun run --cwd front test:e2e` (Playwright, chromium, workers=1) |

The HTTP contract has its own required CI job `openapi-contract`: it runs the
in-process `back/src/openapi_export.py`, then
`bun run --cwd front gen:openapi --check` against the committed
`front/src/shared/api/generated/openapi.d.ts`. Regenerate with
`bun run --cwd front gen:openapi`; never edit the generated file by hand. The
generator is dev-only and emits types without a client SDK or runtime
dependency.

Aggregators: `just lint`, `just typecheck`, `just test`, `just e2e`.

### Back

- `ruff` with rule `ALL` and explicit exclusions (see `back/pyproject.toml`; Cyrillic `RUF001-003` allowed, docstrings optional, camelCase schema fields `N815` allowed).
- `ty check` — static type checker (not mypy!). Type errors are a red flag.
- `pytest`: `asyncio_mode=auto`, `filterwarnings=error`. **Postgres required**: defaults are `postgres/strong_password@127.0.0.1:5432/dwh`; a dedicated `rc_test*` schema is built **once per session** through `alembic upgrade head`, not `metadata.create_all`. Override `TEST_DATABASE_URL`/`TEST_SCHEMA` for an isolated instance. Production schemas are rejected by the fixture. The conftest normalizes the host in `TEST_DATABASE_URL` and `POSTGRES_HOST` from `localhost` to `127.0.0.1`: on Windows, `localhost` resolves to `::1` first and Docker Desktop silently drops that attempt until the TCP retransmission timeout (~21 s per fresh connection), which turned timing-sensitive WebSocket tests (50 concurrent sockets, presence heartbeat) into permanent `hello`-timeout flakes. An explicit `TEST_DATABASE_URL` is normalized the same way; `localhost` in non-DB contexts (front URL, CORS) is unaffected.
- Run migrations before starting a hot-reloading backend after model/schema changes (`just migrate`, then `just dev`). The watcher observes application files and can restart workers while a new ORM column is still absent; that creates avoidable 500s until the migration is applied. Never run pytest processes concurrently: migration/real-schema fixtures share database resources.
- **Test isolation is transactional, and that is what keeps the suite at ~3.5 min.** `db_session` opens ONE outer transaction and joins it with `join_transaction_mode="create_savepoint"`, so a `commit()` inside the code under test commits a SAVEPOINT and the teardown still discards everything. Recreating the schema per test (`DROP SCHEMA` + `alembic upgrade head` + seed) cost ~8 s per test — 37 min for the suite — and bought nothing the rollback did not already give. Two escape hatches, both opt-in markers, because some tests genuinely need a real database: `@pytest.mark.migration_schema` (they rewind/stamp/drop the chain and get `MIGRATION_SCHEMA`, a schema of their own) and `@pytest.mark.real_schema` (concurrency, rollback and outbox tests whose commits must be visible to a SECOND connection; they get a freshly migrated schema and TRUNCATE it afterwards). `my_engine` deliberately uses `NullPool`: sharing `test_engine`'s pool let a rolled-back connection's advisory project lock block the real one, which hung the suite. Ownership rules: `test_engine` belongs to the tests (one WS test asserts its pool drains to zero), `db_session` never occupies a slot in it.
- `TEST_COLLAB_BACKEND=memory` is the local default. For the complete suite on real Valkey, set `TEST_COLLAB_BACKEND=valkey`, `TEST_VALKEY_URL=redis://127.0.0.1:16379/15`, and `TEST_VALKEY_RESET=1`. **DB 15 is flushed before/after each test**: use only the disposable CI Valkey instance, never a shared/dev/production server. The explicit opt-in and `/15` guard prevent accidental use of the application's DB 0. Do not run both store modes concurrently against the same test schema or Valkey database.
- Test files: `back/tests/` (`test_collab.py`, `test_raw_materials.py`, `test_approval.py`, `test_local_login.py`, `test_auth_scenario.py`, `test_export.py`, `test_config.py`). Fixtures `client` (HTTP, ASGI), `db_session` (clean seed), `signed_identity_headers` — in conftest.
- Test emails — `@example.ru` (validators reject `.local`/`example.com`).

### Front

- `oxlint --fix`, `stylelint --fix` (CSS), `oxfmt` (oxc formatter), `tsc --noEmit`.
- **Stylelint** covers the hand-written CSS (`src/app/globals.css`): wrong/duplicate declarations, unknown properties, broken selectors, longhand pairs that silently collapse. Config — `front/stylelint.config.mjs`. It is `.mjs` rather than `.ts` on purpose: stylelint reads a TypeScript config through cosmiconfig, which calls `typescript.findConfigFile` and `typescript.transpileModule`, and this project runs **TypeScript 7** — the native port, whose JS entry point exposes only `{ version }`. A `.ts` config therefore dies with `typescript.findConfigFile is not a function`; making it work needed a shim faking four TypeScript APIs before every run, which is not worth it for a config file. `oxfmt` owns formatting, so the rules do not police style. `bun run lint` / `lint:check`, `just lint` and CI (`bun run lint:check`) run it together with oxlint, and `front/prek.toml` has a CSS-only hook so a stylesheet commit is checked too.
- **A new file directly in `front/` needs a `!` line in `front/.gitignore`** — that file is deny-all (`*` then explicit whitelists), so an unlisted config silently never reaches the repo (this is how a `stylelint.config.*` spent a while "not running" while being ignored).
- **Attention:** `bun format` (oxfmt) may rewrite line breaks in untouched files (regularly touches `src/shared/collab/use-collab-room.ts`, `ws-client.ts`). After format: `git status`/`git diff` — if the diff on foreign files is empty, restore them with `git checkout -- <file>`.
- **A11y label rule (dev-log noise):** every HeroUI/react-aria form control **without a visible `Label` must have an `aria-label`** — `SearchField`, `Autocomplete`, the `SearchAutocomplete` pre-mount `TextField` fallback, etc. Missing it makes react-aria warn on every mount ("If you do not provide a visible label…"). The warning exists only in dev builds (`NODE_ENV !== 'production'`), but it floods `docker logs` and drowns real errors. The label is user-facing → Russian, short (`aria-label="Найти актив"`). Don't chase other a11y rules — only this label rule; visible `Label`s (e.g. in `profile-modal`) and buttons with text are already fine.
- **Dialogs dismiss the same way everywhere.** Every `AlertDialog.Backdrop` and `Modal.Backdrop` carries `isDismissable` and `isKeyboardDismissDisabled={false}`: an open dialog always closes on Escape and on a click in the empty area, including while its action is pending. HeroUI's defaults are NOT uniform (`AlertDialog` blocks both, `Modal` allows both), so the props are set explicitly at each usage instead of inherited; never wrap the backdrop's `onOpenChange` in an `isPending` guard — that silently disables Escape exactly when the user wants out.
- Unit tests — bun test (happy-dom), in `__tests__` next to the code.
- **The oxlint plugins are enabled explicitly** (`front/oxlint.config.ts`): oxlint ships with only `unicorn`/`typescript`/`oxc`, so React, imports and the test helpers go unchecked by default — and an `eslint-disable` comment for a plugin that was never loaded is silently dead. Rule names are oxlint's own (`react/exhaustive-deps`, not `react-hooks/exhaustive-deps`). `vitest` is enabled, not `jest`: the runner is `bun test`.
- **`react-perf` findings need classification, not a blanket verdict.** They ask for memoized JSX props, which only pay off under `React.memo` — and there is no `memo()` in `front/src`: the project relies on **React Compiler** (`reactCompiler: true` in `next.config.ts`), which memoizes JSX props, object literals and arrow functions itself. Test-harness findings, DOM intrinsic attributes and compiler-optimized functions are hints; findings inside functions where compiler 1.0.0 bails (`try`/`finally`) are real debt. The current rule/reason table is in `docs/FRONTEND-REFACTOR.md` §B2. The same distinction applies to `eslint/no-await-in-loop` (sequential server requests on purpose) and `eslint/no-shadow` (inner `row`/`value` names).
- **«Maximum update depth exceeded» — the shape of it, and how to find it.** React aborts after ~50 nested updates when a component keeps calling `setState` from something that re-runs on every render. In this codebase it is almost always the **publish loop**, not a component bug:
  1. a section publishes its action state from an effect — `onExportState({ pending, onExport })`, `onUndoState({…})`, `onGridStatsChange(stats)` — building a **fresh object** each time;
  2. the workspace stores it (`setDictExportState(state)`) unconditionally, so React re-renders it;
  3. the section re-renders, the effect's dependency changed, and it publishes again → loop.

  The dependency that changes is usually a **callback**, because call sites pass `fileName`/`request`/`onCopy` **inline**, and any hook that puts such an argument in a `useCallback` dependency array returns a new function every render. Two ways out, both already in the code:
  - keep the callback STABLE at the source — hold the inline inputs in refs (`shared/ui/use-table-export.ts` is the model: `fileNameRef`, `requestRef`, `pendingRef`, and `[gridRef]` as the only dependency);
  - ignore same-content publications at the sink — `samePublishedState` / `updateClipboardActions` in `raw-materials-workspace.tsx`, which compare by value and skip functions.

  **How to find it fast** (this took hours of guessing, so follow the order): instrument ONE counter in the suspect component's body (`console.warn('DBG', n++)`), reload, and read `browser_get_console_logs` — if the child renders ~100× while the parent does not, the loop is in the child; if both do, it is the publish loop. Then tag every `useEffect` body the same way and see which number repeats — that effect names the setter and the dependency. Do NOT theorise from a stack trace first: React's frames are all `commitAttachRef`/`setProps`/`forceStoreRerender`, which says *that* a store re-rendered, never *which* of our calls did it. And **verify each candidate by reverting it** — several plausible "fixes" (memoising an `options` array, stabilising a `ref` callback, guarding a stats setter) were applied and had no effect, because they were not the loop.

  The regression test is `shared/ui/__tests__/use-table-export.test.ts` — it asserts the callback keeps ONE identity while its inline inputs change every render, and it fails if the dependency array is widened again.

### Front styling (Tailwind vs plain CSS)

Tailwind 4 is a hard dependency of HeroUI — `@heroui/styles` is built on it (`@tailwindcss/postcss` in `postcss.config.ts`), and utilities like `text-muted`, `bg-background`, `text-danger` come from HeroUI's theme layer mapped to the CSS variables defined in `front/src/app/globals.css`. The question is not "Tailwind or not" (it can't be removed without dropping HeroUI) but where the boundary sits:

- **Semantic, recurring UI** (grid, table footer, collab bar, toolbar, autocomplete, action bar) — plain CSS classes in `front/src/app/globals.css` (BEM-ish names), themed via the variables (`var(--text)`, `var(--muted)`, …) with media queries and state selectors. This is the project's main vocabulary.
- **One-off layout** (loading/error states, the blocked page) and **HeroUI slot overrides** (`Card.Content className="p-8"`, `size-4` icons, `Skeleton` shapes) — Tailwind utilities inline. Don't invent a BEM class for a single use.
- **One pattern = one vocabulary:** don't express the same visual in both ways in one component — e.g. muted text is either the `text-muted` utility on a HeroUI slot or `color: var(--muted)` in a class, not both in the same tree.
- A utility that spreads to several places graduates into a class in globals.css (rename the usages in the same change).

### e2e (Playwright)

Select the authentication environment explicitly: `bun run --cwd front test:e2e --project=smoke` uses local login; every suite now runs in that one project (the former `--project=keycloak` group signed in through SSO and was never started by CI, so its hover and dictionary regressions went unchecked — the suites moved to the shared local-login helper instead). The smoke helper honors `E2E_BASE_URL`. Missing local login is a failure, never a silent skip. Probe files are excluded from discovery and Git.

Both projects require a running stack and seed. `just e2e` selects smoke; its default origin is the local proxy `https://127.0.0.1` (self-signed cert accepted in Playwright config), while CI overrides it with the isolated stand's `http://127.0.0.1:15000`. The smoke project also includes clipboard and collaboration regression tests: login/logout, rejected passwords, anonymous redirects, both workspaces, persisted price/renovation edits, disabled Ctrl+A on renovation, undo/redo, sorted Excel paste, Russian-layout copy, reference validation, two-user lease denial/update propagation, asset-scoped presence and multi-tab selection. Do not run either project against an unprepared stack.

### GitHub Actions

`.github/workflows/ci.yaml` is the single CI entry point (PRs to main/dev, pushes to main/dev, manual runs and reusable release checks). Configure **CI required** as the required branch-protection check. There are no workflow path filters that could leave that check pending.

`.github/workflows/dependency-review.yaml` is the separate package review: on PRs to `main`/`dev`, `actions/dependency-review-action` fails on a known-vulnerable (`moderate` and up) or badly licensed (GPL/AGPL/LGPL) addition. It is deliberately its own workflow so the review runs on every dependency change without widening `ci.yaml`; its `dependency-review-gate` job exists only to keep a required check green on the push events, where the review itself is skipped.

- Backend: locked dependencies, Ruff lint/format, ty and the **entire pytest suite in a memory/valkey matrix**, with PostgreSQL 19 and Valkey 8. Each matrix job owns its disposable services. XML/JUnit and raw coverage data are uploaded separately. A required coverage job merges both runs and enforces 80% combined statement/branch coverage; neither individual transport run exercises the other implementation. Dedicated cross-connection tests additionally exercise server TTL, pub/sub and lease ownership. Missing Valkey is a CI failure, not a fallback to MemoryStore.
- Frontend: **Bun 1.4.5 is pinned exactly** (the floating `1.4` once resolved to a different patch than the validated local suite — coverage output and Playwright must not drift with a patch release), generated Next route types, TypeScript, oxlint, stylelint, oxfmt and Bun tests with LCOV. Next type generation is required before typecheck in a fresh checkout.
- Monitoring images are pinned in `infra/compose.monitoring.yaml`: Alloy `v1.22.0`, Loki `3.7` (alias), Prometheus `v3.16.0`, Alertmanager `v0.35.1`, Grafana `13.3.2-slim`. The `config` job runs `promtool` from the **same** Prometheus tag and `rhysd/actionlint:1.7.12`; `just drift-check` re-checks the shared config copies. Re-validate the Alertmanager config/template and Grafana provisioning whenever these move.
- Configuration: actionlint with ShellCheck plus semantic Compose validation (including custom `!override` tags). A separate step runs `infra/test_check_host_binds.py` and `infra/check_host_binds.py`: the latter parses **rendered** `docker compose config --format json` for both stacks and fails on any host-wide publication except the justified nginx ports (80/443) and front's 5000, so a future `0.0.0.0` mapping cannot pass CI. See `docs/ARCHITECTURE.md`, «Published-port contract».
- Production: build the current tree and run `just migrate-docker` plus `just seed-docker-data` (both one-off containers from the freshly built image, no host uv); start the same images with two backend workers and run Chromium regressions. The image contains no local Excel workbook. `infra/compose.ci.yaml` never loads the developer's `.env` or log directories; loopback ports are 15000/18000 for front/back and 15432/16379 for PostgreSQL/Valkey. Only that isolated CI stand lets browsers connect directly to the backend WS port (`18000`); the non-CI stack publishes front on all interfaces and back on 127.0.0.1 (see the published-port contract). Its `front` service gets a synthetic `SUPPORT_MAIL` fixture (contract — `docs/ARCHITECTURE.md`) so the header control renders and a smoke assertion guards it; the `mailto:` is never followed.
- All jobs have timeouts; reports and container logs are retained for seven days. The stack is removed even on failure.
- Release tags `vMAJOR.MINOR.PATCH` invoke the same CI on the tagged commit, then publish the tested image archive to GHCR (version and full commit SHA tags). Images are not rebuilt after tests. No automatic server deployment or mutable `latest` tag is performed.

Local reproduction: build with `docker compose -f infra/compose.ci.yaml build`, start `postgres valkey` with `up -d --wait`. **Seed the external `dict` schema first** (migration `0035_logistics_rates` has FOREIGN KEYs into `dict.orgs` and fails loudly without it), then migrate, then insert data. The Docker path needs no host uv: let the recipes rebuild the `prod` image and set `ALLOW_SEED=1` / `ALLOW_LOCAL_DB=1` (and `POSTGRES_HOST_DOCKER=host.docker.internal`, `POSTGRES_PORT=15432`, the throwaway `POSTGRES_SCHEMA` / `LOGISTICS_DICT_SCHEMA`), then run `just seed-docker-dev-dict` → `just migrate-docker` → `just seed-docker-data` → `just seed-docker-current` (`seed-docker-data` already ensures the `mappings` project and admin link via `seed_mappings()`; `just seed-docker-mappings` is a standalone idempotent alternative under the same gates). The legacy host path remains: set `DATABASE_URL=postgresql+asyncpg://postgres:ci_password@127.0.0.1:15432/rc_ci`, `POSTGRES_SCHEMA=rc`, `AUTH_SECRET=ci-only-secret-at-least-32-characters-long`, run `uv run --directory back python -m src.scripts.seed_dev_dict --yes` then `uv run --directory back python -m migrations.upgrade`. CI's «Initialize isolated database» step uses that host path in the same order. Start the app with `up -d --no-build --wait back front`, set `E2E_BASE_URL=http://127.0.0.1:15000` and run the smoke project. Cleanup only this isolated project with `docker compose -f infra/compose.ci.yaml down --volumes`.

Keycloak-specific SSO checks and large-workbook performance checks remain explicit local checks; they are not represented as passing PR checks. Corporate SSO, external nginx/TLS and deployment rollback require a separate staging environment. Unit/component tests cover API errors/contracts, signed sessions, WebSocket lifecycle/protocol, grid edit mapping, export and real HeroUI tab selection; they do not imply exhaustive UI coverage.

### Nightly heavy suite (P1-9)

`.github/workflows/nightly.yaml` is the heavy, report-oriented suite. It is **NOT** part of `CI required`: branch protection requires only the exact `CI required` check emitted by `ci.yaml`, and every nightly job name is prefixed `Nightly` so a scheduled run cannot shadow a per-PR check by name. Neither `ci.yaml` nor branch protection changes.

- **Schedule:** `17 3 * * *` — daily 03:17 UTC, off-peak for the European working day and clear of the 02:00 UTC backup / 03:00 UTC Sunday restore drill (`docs/RUNBOOKS.md`). `workflow_dispatch` runs the same jobs from any branch. Scheduled runs execute on the default branch. Verify their results in GitHub Actions.
- **Jobs:** `Nightly workflow and Compose validation` (pinned `rhysd/actionlint:1.7.12`, both compose files); `Nightly backend (memory|valkey)` — the full pytest matrix with the same disposable Postgres 19 / Valkey 8 services, env and coverage flags as `ci.yaml`; `Nightly combined backend coverage` — merges both legs and enforces the same 80% floor; `Nightly dependency audit and freshness (report-only)`; `Nightly gitleaks (existing green gate)`; `Nightly production image smoke` — builds both prod images and runs the Playwright `smoke` project on the isolated CI stand; `Nightly k6 load (scaled-down)` — all five `load/` scripts with fixed N=20 / 30 s inputs (not a 300-client certification); `Nightly Docker seed smoke` — pinned `seed-docker-dev-dict` → `migrate-docker` → `seed-docker-data` → `seed-docker-current` in throwaway schemas, with gate-negative proofs and scratch cleanup.
- **`Nightly Docker migration smoke`:** builds the `prod` image and runs the one-off preflight + `migrations.upgrade` to `head` in two throwaway schemas (app + dict fixture) on the disposable CI Postgres, asserts `alembic current = 0056_delivery_timestamp_defaults` (the verified `alembic heads` head), then drops both schemas. It never touches `rc` or a persistent/non-disposable DB; `ALLOW_LOCAL_DB=1` there confirms only the disposable compose target. Not a required PR gate. Details — `docs/RUNBOOKS.md`, «Containerized migration».
- **`Nightly Docker seed smoke`:** builds that image once, proves the gate negatives (missing `ALLOW_SEED` / `ALLOW_DESTRUCTIVE_SEED` / pin → exit 2, no container started), then runs the pinned, gated `seed-docker-dev-dict` → `migrate-docker` → `seed-docker-data` → `seed-docker-current` chain twice on throwaway app + dict schemas and drops both schemas in a `trap`. No host uv, no destructive seed, no prod data and no live 0042/0043 rollout. Not a required PR gate. Details — `docs/RUNBOOKS.md`, «Containerized seeds».
- **Security policy (day one):** `pip-audit` and `bun audit` are **REPORT-ONLY**. They audit the exact locked runtime set (`uv export --directory back --locked --no-dev --no-hashes` → `pip-audit --no-deps`) and the frozen frontend lockfile; exit codes go to `nightly-dependency-reports/scan-status.txt` and the step summary and never fail the job. Promote them to blocking only after a clean baseline and owner approval. `bun audit` skips the three `@revolist/*` trial packages (their private registry answers 404) — a known coverage gap, not a clean bill of health. gitleaks stays **blocking** because it is already a green per-PR gate; it is reused unchanged. No runtime dependency is added: `pip-audit` is fetched ephemerally with `uvx --from pip-audit==2.10.1`.
- **Artifacts:** `nightly-backend-reports-{memory,valkey}` (JUnit, XML coverage, raw coverage data), `nightly-backend-coverage-combined`, `nightly-dependency-reports` (exported locked runtime requirements, pip-audit JSON, bun audit JSON + stderr, `uv tree --outdated`, `bun outdated`, status), `nightly-browser-and-container-reports` (Playwright HTML, test results, container logs) and `nightly-k6-load-baseline` (five k6 logs + container logs). All use **7-day retention**, matching `ci.yaml`; the isolated compose stack is removed even on failure.
- **Dispatch:** `gh workflow run nightly.yaml` (any branch); inspect with `gh run list --workflow=nightly.yaml` and `gh run view --log-failed`. A manual nightly does not change branch protection either.
- **Notification state (no wiring):** there is **no CI → Alertmanager/SMTP route** in this repo. Verified 2026-11-27: `gh api repos/XIIIMICT/ReportCollector/hooks` → `[]` (no repository webhooks), and no workflow step posts to Alertmanager, e-mail, chat or issues — `GITHUB_TOKEN` is used only for gitleaks, dependency review, CodeQL and GHCR. The Alertmanager + Postfix relay in `infra/alertmanager/` delivers **Prometheus rule alerts** from the monitoring stand (canonical mail section in `docs/ARCHITECTURE.md`); it does not watch GitHub Actions. Nightly failures therefore surface only in the Actions UI and GitHub's own notifications to subscribed watchers (subject to personal settings). This matches the EL finding in `excel_loader/docs/WORKFLOW.md`, «Nightly notifications». **Missing wiring, deliberately not invented:** (1) a receiver/webhook route in `infra/alertmanager/alertmanager.tpl.yml` (rendered by `infra/alertmanager/entrypoint.sh` at container start) plus a repository secret holding its URL/auth; (2) a `failure()` step in this workflow or a `workflow_run` listener that posts run metadata to it. Choose the route with the maintainer; never hardcode a webhook URL or credential. Until then the Actions UI / `gh run list --workflow=nightly.yaml` is the source of truth.

### CodeQL security analysis

`.github/workflows/codeql.yaml` is a separate advanced-setup security workflow for JavaScript/TypeScript, Python and GitHub Actions. It runs on pushes and PRs to `main`/`dev`, manual dispatch, and weekly on the default branch. Scheduled runs and the manual-dispatch UI require the workflow on the default branch. There are no path filters, so Python-only changes and dependency changes are analyzed too.

All three languages use `build-mode: none`: no Bun/uv dependency installation, Next build, database, Valkey, Keycloak or production secrets are needed. GitHub-hosted Ubuntu 24.04 supports CodeQL Action v4. Each language has its own analysis category and a 20-minute timeout; newer runs cancel obsolete runs on the same ref.

Code scanning must be enabled in repository settings; private repositories require GitHub Code Security availability. The repository was private when the audit failures were recorded, so a `visibility` job now queries the GitHub API and **skips the analysis only for private repositories**; the analysis itself is unchanged for public ones. Use advanced setup for this workflow, not a simultaneous default-setup configuration. Findings are uploaded to Security / Code scanning. These checks are separate from `CI required`: configure a code-scanning ruleset or the language checks in branch protection if they must block merges. A successful analysis means the scan completed, not that no alerts exist. GitHub permissions, licensing and actual extraction results must be verified in the first hosted run.

### New database versus existing database

The 2026-09-07 consolidation replaces the fifteen historical revisions with the frozen `0001_baseline`. This was explicitly authorized for installations already at the old head. Do not edit this applied baseline again: future changes require new revisions.

- **New empty database:** `uv run --directory back python -m alembic upgrade head` creates the schema and all tables transactionally. No bootstrap command is needed.
- **Existing database at `0015_plan_row_col_218`:** this legacy adoption path is **no longer supported after migration 0041**. The rename/rebuild of `r_plan_rows` means `adopt_baseline` (which compares the CURRENT model with the pre-adoption schema) sees 216 add/remove columns and correctly refuses. The live database is on 0040+, so no installation needs this transition; a genuinely old database must be rebuilt from a backup through a current release instead. The wrapper's pruning of retired revision files (below) is unchanged.
- **Migration 0041 (`r_plan_rows` semantic names) is a table REBUILD.** It creates a new table in the form's physical column order, copies every row with an `INSERT … SELECT`, drops the old table and renames in ONE transaction, then recreates the PK, 14 indexes, 8 FKs and all column/table comments. PostgreSQL holds `ACCESS EXCLUSIVE` for the whole copy: on the ~261k-row / 824 MB dev table it needs a maintenance window (stop `rc-back-dev`/`rc-front-dev` first), ~1.6–2 GB peak disk plus WAL, and a rollback after COMMIT is another rebuild. `just migrate` was run against the dev database with the stack stopped on 2026-11-24 and all 261 419 rows survived. 88 proposed names exceeded PostgreSQL's 63-byte identifier limit; the owner approved a deterministic shortening rule (`plan_after_proposed_adjustment` → `adj`, `thousand_rub_ex_vat` → `k_rub`, `construction_works` → `cw`, …), frozen in the migration and the frontend decoder. `col_002` stays as the synthetic asset column. Pre-0041 legacy-adoption tests are skipped with that reason.
- **The wrapper prunes the retired chain's revision files first.** A checkout updated in place (a plain `git pull`, which never deletes files) keeps the fifteen deleted revisions as untracked files; because the new chain reuses some numbers, Alembic would see several heads and fail with «Multiple head revisions are present for given argument 'head'». `migrations.upgrade`/`adopt_baseline` therefore delete exactly the known historical filenames (and their stale bytecode) before reading `migrations/versions`. An unexpected extra revision is left in place, so a genuine conflict still surfaces.
- **Already adopted database:** use `just migrate` normally. Never run baseline downgrade on a populated database: it drops application tables. Restore the backup and previous release for rollback of the transition.

Migrations and `alembic.ini` are now copied into the **`prod` runtime image** so the one-off container is the same image as the deployed app (see «Containerized production migrations»). The older host/CI path (`just migrate`, or `uv run … -m migrations.upgrade` with the same release checkout) is still supported but is the legacy/host-deps route. Tests cover an empty upgrade/downgrade roundtrip, all-column business-data snapshots before/after adoption, rollback of completed DDL/sequences/defaults/revision markers, and refusal of revision/schema/enum drift. These fixtures reproduce the known legacy schema variants; they are not a restored production backup. Production adoption itself remains an operator action; CI does not connect to production.

### Transactional journal upgrade

After baseline adoption, run `alembic upgrade head` from this checkout to apply `0002_transactional_journal`. Stop all old application workers first: this is not a mixed-version rolling upgrade. Back up PostgreSQL before the maintenance window, apply migrations on the host, start the new images, and verify `/ready` and a save/undo/reconnect smoke test. Do not run `seed --reset` on an existing installation.

Business rows are preserved. Existing temporary Valkey undo stacks are not imported; users start fresh history. New history lives in PostgreSQL, is capped at 500 actions per session/form and expires after 24 hours of inactivity. Downgrading the new migration removes its history/revision/outbox tables (including pending notifications), not business data; do not downgrade while workers are running.

`0003_reference_created_default` preserves the `DEFAULT now()` on `r_reference_values.created_at` originally introduced by legacy `0008`. The old `create_all` path and frozen baseline omitted this default. Adoption accepts these two known variants only; arbitrary timestamp defaults still fail validation. `just migrate` converges both variants to `now()` without changing existing timestamps. Already-adopted installations also receive this correction through the new revision; applied baseline/journal migrations are unchanged. Downgrading 0003 removes only the default, restoring the frozen 0002 schema; it does not change timestamp values. An upgrade failure rolls back both adoption and this DDL.

`0004_block_codes` renames the renovation responsibility-block labels of the native `r_block` enum from the owners' surnames (`tashpaev`/`borodiichuk`/`babaeva`) to the directorates (`tech`/`ksir`/`mto`). It creates a new enum type, remaps every `r_user_roles.block` value with `CASE` (`… ELSE NULL`), swaps the column type and drops the old type — old values are translated, never dropped, so no business row is lost (verified: legacy rows with the surname labels migrate to the matching directorate codes and the enum ends with exactly `{tech,ksir,mto}`). The `ALTER COLUMN … TYPE` takes a brief `ACCESS EXCLUSIVE` lock on `r_user_roles`; run it in the maintenance window with workers stopped, as with the other revisions, so the `lock_timeout=30s` guard does not fire. `migrations.adopt_baseline` recognises the pre-rename `r_block` labels as the known in-flight state, so an as-yet-unadopted `0015` installation still adopts and then converges through `0004` in the same `just migrate` run; any other `r_block` label difference is still rejected as schema drift. The downgrade maps the codes back to the surnames.

**Adoption tolerates six legacy-only variants** (found when adopting a real `0015` installation):

1. Indexes SQLModel named after the model class (`ix_app_user_email`, `ix_rm_asset_raw_material_…`, `ix_rm_report_snapshot_…`) instead of the current table-based names (`ix_app_users_email`, `ix_rm_asset_raw_materials_…`).
2. A column whose uniqueness is a `UNIQUE CONSTRAINT` plus a plain index instead of one unique index (`r_assets.code`).
3. The `r_reference_values.metadata` column the models dropped (nullable, unused).
4. The `r_plan_rows.col_218` column: on a pre-adoption `0015` schema it is the retired «Корректировка» (dropped by `0007`), while the current model declares the SAME name for «Номер сметы» (added back by `0040`). The name alone no longer marks it as a legacy-only extra — adoption compares type/comment instead.
5. Indexes the model declares that a pre-adoption schema lacks because migrations create them AFTER the baseline (`ix_user_roles_project`, `ix_r_user_roles_project` from `0005_user_role_project_indexes`).
6. The two `rm_raw_material_prices` audit timestamps (`business_plan_updated_at`, `storage_standard_updated_at`) still `TEXT` before `0006_price_audit_timestamps` rewrites them.

A `remove_index`/`add_index` pair over the same table and columns counts as equivalent (name and uniqueness-form differences only), the matching dropped constraint is accepted, extra columns are preserved, a missing post-baseline index is allowed only through the closed `_LEGACY_MISSING_INDEXES` list, and the audit-timestamp type/nullability/default changes only for those two columns and only toward the expected `timestamptz` / nullable / no-default shape (`_LEGACY_PRICE_TIMESTAMPS`). Anything else — an unpaired index, a different column set, an unknown extra column, an index not on that list, a type change on another column — still fails closed. The refusal names objects (`remove_index rm_x(col) [ix_…]`, `remove_constraint r_assets(code)`), not a raw dump.

`0007_drop_plan_correction` drops the obsolete `renovation_plan_rows.col_218` («Корректировка»). It was the fallback object code for the work ID when the defect statement was absent; the specification defines a composite object code for that case instead, so the field is neither read nor written anymore. Its form-JSON slot used to be hidden via `form_schema.HIDDEN_FIELDS` (removing it from the JSON would shift every later field's `position`); that gap is now gone. `0040_renovation_estimate_number` re-adds the column under the SAME name for the new editable text field «Номер сметы» — the first column of the «2) Дирекция КСиР» block — with the positions/ordinals/Excel ranges re-based to stay continuous. There was no business data in the retired column, so no conversion was needed; the new column's comment comes from `field_header_paths()` like every other `col_*`.

Local login semantics and corporate proxy download exceptions are intentionally unchanged. Capacity/load tests are out of scope for this change; the target of 50 concurrent users is not a measured service-level guarantee.

### Price audit timestamps and PostgreSQL 14

`0006_price_audit_timestamps` turns `rm_raw_material_prices.business_plan_updated_at` / `storage_standard_updated_at` from `TEXT` into `timestamptz`. Production still runs PostgreSQL 14, so the migration cannot use `pg_input_is_valid` (PostgreSQL 16+): it creates a throwaway plpgsql wrapper (`rc_migration_0006_safe_timestamptz`) that folds an unparseable legacy value to `NULL` and catches only `data_exception` (never a timeout/cancel), then drops it. A new migration that needs a safe cast must stay within the PostgreSQL 14 function set.

The same applies to **runtime SQL**, not just migrations: CI runs PostgreSQL 19, production runs 14, and a query using a feature newer than 14 breaks only for the customer. `casefold()` and the `pg_unicode_fast` collation are 18-only (a facet search built on them failed in production with `collation pg_unicode_fast for encoding utf8 does not exist`). `lower()` is no substitute — its mapping follows the database collation, so a `C` database leaves Cyrillic uppercase untouched. The identification-code fold therefore uses a portable, locale-independent `translate`/`replace` expression (`_ID_FOLD_UPPER`/`_ID_FOLD_LOWER` in `renovation/service.py`). Test such SQL against a PostgreSQL 14 container, not only against the CI version.

### Renovation computed fields (backfill)

The renovation importer skips every calculated field (`_SKIP_FIELDS`) and `read_plan_rows` returns stored values without materializing, so imported/adopted rows have blank formula columns until each row is edited. `recompute_plan_rows` (service) fills them; it is exposed as `just recompute-renovation-plan` (`uv run --directory back -m src.scripts.recompute_renovation_plan`, optional `--plan-id`). It runs once after importing a plan and whenever the formula definitions change; on PostgreSQL 14 it needs no schema change (data only). `just recompute-renovation-plan` is the standalone backfill; `just seed`/`just seed-renovation` also recompute their demo rows, so a fresh seed is already consistent. The backfill streams rows by primary key and writes one batched `UPDATE` per 1000 rows, only for rows whose derived values actually changed (~4 min for 306k rows when every row changes; a per-row ORM flush is ~12 min). The importer passes `row_ids` — exactly the rows it inserted/updated — so a ~20k-row load recomputes ~20k rows, not the whole plan. `recompute_plan_rows` reports scanned-row progress after every batch; the import job exposes `parse`/`write`/`recompute` phases with a total of twice the preflight's row count (one half for the write, one for the recompute). `revision`/`updated_at` are left untouched (it is a data fix, not an edit), and nothing is broadcast — reload clients after running the full backfill on a live plan.

`just seed-renovation` / `--renovation` **truncates the reference catalogs and the plan** (`RENOVATION_TABLES`: plan rows, plans, reference values) before re-seeding; the truncate commits in its own transaction, so a failure leaves those tables empty (the enterprise and user dictionaries survive). Take a backup first, and if it does fail, re-run `just seed-renovation` (the catalogs come back from the static `REFERENCE_OPTIONS` and the plan from the 4 demo rows). User edits to the working plan are **not** recoverable from the seed — restore the backup for those. Real plan data is loaded through the production Excel import endpoint, which is batched and independent of the seeder.

## Pre-commit (prek)

Root `prek.toml` - builtin hooks (large files, merge-conflict, yaml, eof, trailing, mixed-line-ending `--fix=lf`, fix-byte-order-marker); `back/prek.toml` - ruff format, ruff check --fix, ty check, uv lock; `front/prek.toml` - bun lock, oxfmt, oxlint, stylelint (CSS only), bun test, tsc. Run on `git commit` (`prek install`). If pre-commit fixed something itself - recheck the diff and commit again.

The frontend JS/TS hook calls `bunx oxlint --fix` directly so prek's file list
cannot be forwarded to stylelint as CSS. The separate stylelint hook accepts
only CSS files. The root large-file guard excludes exactly the two versioned
`docs/kppk/kppk_f_realization[_plan]_202610160910.sql` seed dumps; all other new
files retain the default limit.

**Nested configs run from their own directory.** `back/prek.toml` and
`front/prek.toml` are picked up as the hooks for files under those folders, and
prek executes each hook **inside that folder** — so every `entry` is a plain
local command (`uv run ruff check --fix`, `bunx oxlint --fix`) and every `files`
pattern is relative to it (`\.py$`, not `^back/.*\.py$`).

**Formatters and linters see only staged files.** `ruff format`, `ruff check`,
`ty check`, `oxfmt`, `oxlint` and `stylelint` receive exactly the STAGED files
(shared hook policy, maintainer decision 2026-11-25); a project-wide formatter
rewrites whatever another agent has open, which turns an unrelated commit into
somebody else's merge conflict. `bun test` deliberately runs the whole suite —
it is a fast (~5 s) regression net, not a formatter. Every checker also runs on
the whole tree in CI, and there is no `manual` stage in any `prek.toml`. Run the
type checkers locally with `uv run --directory back ty check` /
`bun run --cwd front typecheck` or `just typecheck`.

**`--no-verify` is a last resort, and it does NOT skip the formatters.** A commit
made with it must be followed by `uv run --directory back ruff format` and
`bun run --cwd front format` before pushing: CI enforces both (`ruff format
--check`, `bun run format:check`), and a skipped hook has silently shipped
unformatted files more than once.

### Line endings & encoding (LF, UTF-8, no BOM)

The repo is **LF**: `/.gitattributes` (`* text=auto eol=lf`) normalizes every text file to LF in the index and in working copies, overriding `core.autocrlf` — so editors/tools writing LF never cause "phantom" modifications or "LF will be replaced by CRLF" noise, on any OS.

prek enforces it on commit:
- `mixed-line-ending --fix=lf` — rewrites CRLF to LF in staged text files;
- `fix-byte-order-marker` — strips UTF-8 BOMs.

**Write files as UTF-8 without BOM.** Line endings are then irrelevant — git and prek normalize them.

If you get a new checkout on a machine with `core.autocrlf=true` and files show as "modified" with an empty diff: `git add --renormalize .` + `git checkout -- .` once, and/or set `core.autocrlf=false` (`.gitattributes` makes it moot).

## Languages (standard)

Language is chosen by audience: docs are written for their main reader. This is a hard rule, not a suggestion:

| What | Language | Why |
|---|---|---|
| Identifiers, variable/function names | EN | already the case |
| Code comments and docstrings (new **and existing**) | EN | code is read by agents on every task; a single-language codebase beats a mixed one |
| Commit messages | EN | conventional commits require English headers; body — EN, the Why/What/Verified structure stays |
| Agent documentation (`AGENTS.md`, `docs/*`) | EN | hot path: re-read on every task; EN costs ~1.5–2× fewer tokens for the same meaning. Keep the **structure** in mind too: one fact per bullet with a bold lead, so an agent can jump to it instead of reading the page |
| Design history ("why the old version was wrong", "this cost us a production incident") | EN, one clause | keep it — it stops a repeat — but compress it: state the rule, then the symptom in one clause. Full incident narratives belong in the commit message or the module docstring, not in a re-read doc |
| User-facing strings: UI labels, toasts, API errors shown to the user | RU | the product is for Russian users — this is content, not documentation. **Never translate these** |
| Future human/developer documentation | RU | read by humans, not agents |
| Log events: event names (`keycloak_identity_received`) | EN | already the case |
| Log events: message text | RU for now | often duplicates user-facing strings; new purely-diagnostic ones — EN |

## Branching and commits (git-flow-lite)

```
main        ← prod. squash-merge from dev + release tag vX.Y.Z; human documentation is updated here
dev         ← integration. --no-ff merge from feature/*; agent documentation is updated here
feature/*   ← from dev: granular conventional commits (Why/What/Verified)
```

1. **Branches — mandatory, one logical task per branch.** Every meaningful task gets its own short-lived branch from the current `dev`: `fix/<short>`, `feat/<short>`, `docs/<short>` (ASCII, lowercase). Create it BEFORE the first edit; do the whole task on it. **Start the next task only after the previous one is merged into `dev`** — do not pile unrelated work into one branch or work directly on `dev`. Before creating it, check `git status` and the current branch; never discard foreign or untracked work. A single task that touches backend + frontend + docs is still ONE branch, but split into **semantic parts**: one logical change per commit, each with its own Why/What/Verified, so the branch history reads as the reasoning, not as a dump of files.
2. **Commits** — conventional commits: `type(scope): short English summary`. Type: `feat`/`fix`/`refactor`/`docs`/`test`/`chore`; scope — module (`raw-materials`, `collab`, `auth`, `grid`, `docs`, …). Body — three sections, enough context for an agent without token bloat (header ≤ ~72 chars, body 3–10 lines). One commit = one logical change; do not mix a refactor, a feature and a doc fix in a single commit.

```
fix(raw-materials): paste no longer overwrites foreign rows when sorted

Why: screen index ≠ rows[] index under sorting/filtering; the backend
saw asset "deletions" → FK RESTRICT.
What: mappings moved to getVisibleRows() (paste, cut, copy, presence,
canPasteRange).
Verified: typecheck, oxlint, 16 unit tests; e2e not run (no stack).
```

3. **feature → dev:** only after green checks and user confirmation; merge with **`git merge --no-ff <branch>`** — a regular merge commit that keeps the branch's granular history (no squash; squash is reserved for the release boundary into `main`). After the merge, re-run the integration checks affected by the change on `dev`, then delete the LOCAL branch; **never delete a remote branch without permission**. Keep the granular commits for bisect/revert — that is the point of `--no-ff`.
4. **Agent documentation** (`AGENTS.md` + `docs/*`) is updated at this step — not earlier. Exception: landmines are written down immediately when discovered (one line; easy to lose them by merge time).
5. **dev → main:** squash-merge (release boundary, clean changelog), message — branch summary per the template; tag `vX.Y.Z`; here human documentation is updated (none yet — it's separate from the agent docs and updated only for prod versions). Release promotion requires explicit release approval.

### Merge checklist (into dev)

- [ ] the work was done on its own `feat/`/`fix/`/`docs/` branch, split into logical commits;
- [ ] all checks green (CI + local quality table: typecheck + lint + tests on both sides);
- [ ] user confirmed the behavior works (for WS/collab — live check; tests don't replace it);
- [ ] `AGENTS.md` and the matching `docs/*` file updated for the new behavior, in the same change;
- [ ] debug files removed (probe scripts, `debug_*.py`, stray `.mjs`/`.cjs`);
- [ ] no secrets, no foreign/untracked work discarded;
- [ ] merged with `git merge --no-ff`, integration checks re-run on `dev`, local branch deleted (remote branch untouched).

## Definition of done

A task is done only when every box holds. This is the gate the agent applies before reporting completion — not a wish list:

- [ ] quality checks green: back — typecheck + lint + tests; front — typecheck + lint + tests (table above);
- [ ] CI green for the pushed branch/PR (`.github/workflows/ci.yaml`);
- [ ] behavior verified **by hand** where tests can't see it (WS/collab leases and presence, the revo-grid selection/paste, the exported XLSX opening in Excel); tests do not replace this;
- [ ] `AGENTS.md` and the matching `docs/*` file updated for the new behavior, in the same change;
- [ ] no debug artifacts or secrets left behind (`debug_*`, `*-probe*`, stray `.mjs`/`.cjs`);
- [ ] each commit is a conventional commit + Why/What/Verified, one logical change per commit;
- [ ] every ambiguous product/config/process decision was asked, not guessed (see "Working principles").

## Working principles

- **When in doubt, ask the maintainer — do not guess.** If a product, config or process decision is ambiguous (semantics, versions, naming, what to commit, how to interpret a requirement), **stop and ask**; a wrong silent guess costs more than a short question. Safe, reversible technical choices may proceed and be documented, but anything with product or convention weight needs an answer first. Record the answer as a maintainer decision in the commit body or `docs/TODO.md` so the next agent does not re-ask. **Maintainer decision (2026-11-23):** branch/commit rules stay documentation-only — no commitlint, no `commit-msg` hook, no branch-name CI check; prek/CI keep enforcing code quality and coverage only (matches the DocMasker reference).
- **Stop conditions:** if a required tool is missing, ask the user to install it and stop — never substitute an equivalent; if checks are red, do not report the task as done; if the working tree holds foreign/untracked changes, do not reset, checkout or discard them. Ask instead.
- **Minimal changes:** edit existing files, don't create new ones needlessly; follow the file's style.
- **Code-change loop (in this order):** (1) inspect the data path UI → API → service → repository → database/cache/job for the behavior being changed; (2) inspect authorization, transaction and lock boundaries, row/session revisions and outbox/WS publication — a fix that ignores these layers usually moves the bug; (3) add a **failing regression test** that states the invariant before changing code; (4) make the smallest safe change that turns it green; (5) run focused tests, then the full checks from the table above; (6) update the source-of-truth docs (`AGENTS.md` hot line + the matching `docs/*` detail) in the SAME change. Do not write the doc claim before the behavior exists.
- **Read the code before the doc when the two could disagree:** a doc line whose code changed is worse than no line. If a behaviour you touch has a doc bullet, update it in the same change; if you find a stale bullet, fix or delete it rather than adding another.
- **One home per fact:** a fact lives either in the root `AGENTS.md` (hot path, thin index) or in `docs/` (detail) — never duplicated, so the two cannot drift. When the same fact is already in a `docs/*` section, `AGENTS.md` keeps one line plus the file name (e.g. «details — `docs/COLLAB.md`, "Lease, presence, idle"»). Two full copies drift apart and both get read. The root `AGENTS.md` is a **thin index**; it must not accumulate landmines — record those immediately in the relevant section below, or in the matching `docs/` file.
- **Docs are durable, not a changelog:** state how things are now; dates and «removed on …» belong in commit messages.
- **Check before delivery:** typecheck + lint + tests on both sides (table above). After collab changes — `test_collab.py`; after dictionaries/paste — `test_raw_materials.py` + `grid-clipboard.test.ts`.
- **Remove debug artifacts:** probe scripts (`back/tests/debug_*.py`, `front/e2e/*-probe*`) are not committed; the root `.gitignore` silences `*.mjs`/`*.cjs`.
- **Documentation is part of the change:** behavior/timings/protocol changed — update `AGENTS.md` and the corresponding file in `docs/`.
- **Commits** — conventional commits: `type(scope): …` + body Why/What/Verified (template and branching rules — "Branching and commits" above); don't commit or push without the user asking.
- **Git hygiene:** before git operations check `git status` and the current branch (shared repo, foreign edits possible). Don't discard foreign changes.

Migration 0056 removes the redundant report-month index under either its legacy
or current name. Legacy adoption permits those names only for the plain
`rm_report_snapshots(report_month)` index. The unique constraint stays in place.
