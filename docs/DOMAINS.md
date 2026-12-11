# Project domains: КППК, Логистика and Мэппинги

Data-model detail moved from `ARCHITECTURE.md` (Phase 8 split). The system
overview, environment and API contract stay in `ARCHITECTURE.md`.

## Data model (project «КППК», key `kppk`)

КППК copies corporate source tables into the application schema for its
realization, cost and dictionary forms.

The **original data is not in the repository**: `raw.kppk_*` ships as SQL dumps
the operator loads into the database. The seeder only needs the database — plus
three small files of its own in `back/src/kppk/data/`:

- `source_schema.sql` — the structure of the source tables (a fresh or CI
  install creates them from it);
- `demo_source_rows.sql` — a few rows (13 ДЗО, 137 products, one period, one
  row per form) used **only** when the source tables are absent, so every form
  works end to end on a demo install. A real installation loads the actual
  dumps instead and this file is never merged with them;
- `product_matrix.sql` — the product × ДЗО matrix **and** its «Заполняемый
  акциз» flags. This is the one input the source dumps never carried (they have
  products and ДЗО as separate dictionaries); it replaced «Матрица
  продуктов.xlsx» and is the reason no spreadsheet is needed at seed time.

The `dict` schema belongs to another project and is never created or touched.

- **Source schemas** `raw` (`raw.kppk_d_org`, `raw.kppk_d_period`,
  `raw.kppk_d_product_seq`, `raw.kppk_d_raw_seq`, `raw.kppk_f_realization`,
  `raw.kppk_f_realization_plan`, `raw.kppk_f_production_plan`) — created from
  `source_schema.sql` and filled with the demo rows **only when missing**; on
  prod installations they already hold the real data and are only read. The
  `dict` schema is another project's and is never touched.
- **Program copies** (`back/src/kppk/models.py`, prefix `kppk_`): `kppk_orgs`,
  `kppk_periods`, `kppk_products`, `kppk_raws`, `kppk_markets` (the
  dictionaries), `kppk_org_products` («Продуктовые позиции»: product × ДЗО links
  from the matrix), and the read-only `kppk_realization` /
  `kppk_realization_plan` copies for the next phase. Every copy is uuid-keyed;
  the source integer id stays as a unique column (`org_id`, `period_id`,
  `product_num`, `raw_num`) — the seeder's re-copy key and the join key the
  fact/plan copies reference. `product_num`/`raw_num` are admin-editable in the
  UI and stay unique; the dictionary names are unique as well
  (`kppk_orgs.code`/`name`, `kppk_products.name`, `kppk_raws.name`,
  `kppk_markets.code`/`name`, `kppk_periods` by `(month_name, year_num)`);
  several NULL source numbers stay allowed (PostgreSQL treats NULLs as distinct)
  — the matrix brings in products without a number.
- **Normalized references (0024).** The source dumps carry the product NAME and
  the market CODE as free text in every realization row. The copies reference
  them by uuid instead: `product_id` → `kppk_products.id` and `market_id` →
  `kppk_markets.id` (`ON DELETE RESTRICT`) on `kppk_realization`,
  `kppk_realization_plan`, `kppk_cost` and `kppk_production_plan`; the text
  columns are gone. The one and only name comparison happens in the migration
  back-fill (and in the seeder's copy step), and both **abort on an unmatched
  row** rather than skipping it. `kppk_markets` holds «РФ»/«ДЗ»/«БЗ» (code +
  full name), seeded by the migration; the seeder tops it up with
  `ON CONFLICT DO NOTHING`. `uq_kppk_cost_scope` keys on
  `(org_id, period_date, product_id)`. The API contract is unchanged
  (`product`/`region` stay strings) — the backend joins the dictionaries.
- **Seeder** `just seed-kppk` (`back/src/scripts/seed_kppk.py`, one
  transaction): re-copies the source tables on every run (truncate + re-insert,
  audit stamps on the four dictionaries) and rebuilds `kppk_org_products` from
  the matrix. Product and ДЗО names use `normalize_text` for matching:
  trim, collapse whitespace (including NBSP) and replace `;` with `,`. The realization/production copies
  resolve that text into `product_id`/`market_id` on the way in, and the seed
  FAILS on a source row whose product or market is not in the dictionaries
  instead of writing an unresolvable copy. The ДЗО copy keeps the source id,
  code and name only — `raw.kppk_d_org.time_zone` is not copied. A matrix
  product missing in the source dictionary is created without a `product_num`
  under an `@`-prefixed name; a dictionary product missing in the matrix keeps
  an empty ДЗО. The market dictionary is topped up to the source codes («РФ»,
  «ДЗ», «БЗ») when a restored schema left it empty (`markets_created` in the
  counters). The `kppk` project row and its user links are owned by
  `just seed` / self-provisioning, not by this seeder.
- Period generation spans September 2023 through December of the following
  calendar year. Empty generated figures are NULL. An explicit source zero
  remains zero (`_generate_periods` in `back/src/scripts/seed_kppk.py`).
- **Workspace:** «Реализация» and «Себестоимость» precede the product positions,
  raw positions and ДЗО dictionaries. «Пользователи» is visible to admins.
  The realization room follows the selected slice. See `KPPK_TABS` and
  `visibleTabs` in `front/src/features/kppk/kppk-workspace.tsx`.

## Data model (project «Логистика», key `logistics`)

Route point grids and XLSX exports expose `street` and `building`. Legacy
external tables without either column return an empty value for it. Transport
belongs to the delivery route. Organization cards read legacy `orgs.branch`
or resolve `org_branch_id` through `org_branches` in the current contract.

«Ставки» uses application-owned delivery routes and period costs alongside
corporate reference dictionaries. The dictionaries are not copied: the tables live in the external
**`dict`** schema (`back/src/external_dict/schema.sql`) and the API only reads them — no migration
creates them, no seeder writes them, and no endpoint mutates them. The DB role
needs SELECT on `dict.countries`, `dict.transport_types`, `dict.vehicle_types`,
`dict.transport_types_vehicle_types`, `dict.orgs`, `dict.product_groups` (also
the rates' «Номенклатурная группа» reference, with `is_hazardous` and
`tariff_nomenclature char(6)`), `dict.products` and `dict.currencies` (the USD join),
`dict.routepoints`, `dict.routepoint_types`, `dict.regions` and `dict.districts`, plus
SELECT on the operator-loaded `raw.planning_currency_rates`, and REFERENCES on
them for migration `0035`/`0052`/`0054` (the rates table's foreign keys).

- **Rows** (`back/src/logistics/dictionaries.py`): every read filters
  `deleted_at IS NULL` on every table it touches. «Номенклатура»
  (`logisticsProductGroups`, immediately before «Страны») reuses the mappings
  reader: `GET /api/logistics/dictionaries/nomenclature` projects the same
  `dict.product_groups` + `dict.products` tree (see the «Мэппинги» section);
  the tree also exposes «Число вложенных записей» (server-computed direct-child
  count, 0 for leaves, exported and used as the default ascending sort);
  a NULL hazard flag —
  whether on a group or on a product — stays NULL and renders as an EMPTY
  cell (no checkbox placeholder), the same contract as the plan's nullable
  «Наличие МТР». A product's tariff code is always empty.
  `GET /dictionaries/product-groups` returns the flat group options for the
  rates table (`name (code)`), carrying the hazard/tariff flags. Both corporate
  columns are NULLABLE: those flat option readers turn a NULL `is_hazardous`
  into false and a NULL `tariff_nomenclature` into an empty string, because
  the rates' computed «Опасный» is always a boolean.
  «Страны» returns `shortname`, `fullname`, `alpha2`, `alpha3`, the membership
  flags `sng`/`ts`/`brics`/`eu` and the computed `market` (`alpha2="RU"` → «РФ»;
  `ts` or `sng` → «БЗ»; otherwise «ДЗ»); «Активы» returns full `dict.orgs` rows (`branch`, `shortname`,
  `fullname`, `inn`, `prefix_ru`, `prefix_en`, `entry_date`, `exit_date`, plus
  `created_at`/`updated_at` as hidden service columns), ordered by `prefix_ru`;
  the pickers still show only `prefix_ru`. «Типы транспорта и
  подвижного состава» is one transport-type × vehicle-type matrix ordered by transport
  type, then vehicle. The transport types and vehicle types are never exposed
  as separate dictionaries. A type whose mappings are absent (or all point at
  deleted vehicles) keeps one row with an empty vehicle cell.
  «Субъекты РФ» joins `dict.regions` to `dict.districts`; rows are sorted by
  district, then subject code, and the first two columns are merged over each
  district run. «Пункты отправки/доставки» reads `dict.routepoints` and resolves
  the point type, transport type, country and region labels; all readers skip
  soft-deleted rows and a soft-deleted referenced label gets «УДАЛЕНО: ».
- **Fallback**: when a table does not exist, the reader returns a short built-in
  demo list and the payload says `source="fallback"`; the grid shows a warning
  banner. An existing but EMPTY table is a real empty dictionary
  (`source="external"`, no rows) — the fallback never hides it. The existence
  check is `to_regclass`, so a missing `dict` schema is safe.
- **«Ставки»** (since migration 0055: `l_delivery_routes` + `l_delivery_costs`,
  models `back/src/logistics/models.py`, read model `back/src/logistics/rates.py`):
  the project's main table, split into the delivery ROUTE and the delivery COST.
  A route is ONE global row per asset × route × transport, stamped with the
  period it was added (`period_date`, first day of the month); it is shown in
  every period view whose month is >= that start period and its fields are
  read-only. An optional cost row belongs to each period independently. Historical
  costs keep their original periods. The service columns (`createdAt`, `updatedAt`, `updatedBy`) use that period's cost
  row once any cost value or note is filled; if the right side is empty they
  use the route's audit fields. Default row ordering remains route creation time.
  Deleting a route deletes its costs in the same transaction and journals both
  for undo. `product_group_id`
  (`0052_logistics_product_groups`) replaced the NULL text placeholder
  `product`; it has a DB-only FK into `dict.product_groups` and is validated
  against that dictionary like the other references. `0054_logistics_routepoints`
  likewise replaced the text placeholders `origin_point`/`destination_point`
  with `origin_point_id`/`destination_point_id` FKs into `dict.routepoints`;
  a route's two ends must differ. `period_date` is the FIRST day of
  the selected month (the toolbar's month/year selects filter the grid by it and
  stamp a new row). The reference columns (`org_id`,
  `transport_type_id`, `vehicle_type_id`) store the source
  UUIDs and carry FOREIGN KEYs into `dict` (`ondelete="RESTRICT"`), so a
  physically deleted dictionary row cannot be removed while a route references
  it. A soft-deleted one (`deleted_at`) stays valid and the read model prefixes
  its label with «УДАЛЕНО: ». Migration `0055_logistics_delivery_route_and_cost`
  drops the old `l_rates` (no production data had been entered) and creates the
  two new tables with the same external FK targets; `0035_logistics_rates`
  created that original table, `0052_logistics_product_groups` adds the group FK and
  drops the retired `hazard_class_value`/`product` columns; the model keeps plain
  UUID columns, so `SQLModel.metadata` can be built without the external schema
  (the metadata
  comparison in `test_migrations.py` ignores those DB-only FKs). The schema name
  is configurable — `LOGISTICS_DICT_SCHEMA`, default `dict`; the tests point it
  at their own schema. The migration FAILS with a Russian message when the
  external tables are absent: the rates table cannot exist without them. The
  rates endpoints check the same tables at request time and answer `503` with
  «Справочники «Логистики» недоступны …» instead of a raw SQL error, so a
  half-provisioned installation is diagnosable from the UI. A developer machine
  without the corporate dumps can fill the schema with `just seed-dev-dict`
  (`back/src/scripts/seed_dev_dict.py`, local only: it creates the dictionary
  tables — including `product_groups`/`uom`/`products` for «Мэппинги» — and the
  USD rate source in `LOGISTICS_RAW_SCHEMA`, only when missing, with fixed-id
  demo rows; it never drops or alters anything, and the tables it created must
  be dropped before the real dumps are loaded).
- **What is computed, not stored** (`rates.py`): «Направление» (departure country
  market «РФ» → the DESTINATION market «РФ»/«БЗ»/«ДЗ», so Россия → Беларусь is
  «БЗ»; any other departure → destination «РФ» is «Импорт», else «Экспорт»),
  «Опасный» (`dict.product_groups.is_hazardous`) and «ЕТСНГ»
  (`tariff_nomenclature char(6)`, blank-padded in the DB and trimmed in the reader),
  both read through the group reference, and the month-over-month deviations:
  each row read carries the previous month's net rates for the SAME asset ×
  route × transport × vehicle, «руб. без НДС»/«дол. без НДС» are net − previous
  net, and «%» is `(current − previous) / previous × 100` when the previous net is nonzero. «Пункт отправления (А)» and «Пункт назначения (Б)»
  are nullable `dict.routepoints` references; the read model resolves their
  «name (code)» labels and the two ends cannot be equal.
- **Currency and creation:** the draft is saved automatically once the
  required route fields are complete. The backend uses the creation month's USD rate to derive
  the counterpart for each freight/PPR/delivery pair and stores both values.
  Net values sum the stored rates. The periods endpoint lists months with a
  USD rate. Each period's cost cells remain editable while any of the three
  currency pairs is incomplete; zero is a value and note is always editable.
  Once all pairs are filled, the cost cells lock. Undo can restore an empty
  value and reopen the period, provided the session's undo history contains the
  edit; a later month starts with empty, editable costs.
  `GET /api/logistics/rates/report?start=YYYY-MM-01&end=YYYY-MM-01`
  returns `{"periods":[{"periodDate":"YYYY-MM-DD","rows":[...]}]}`
  for every inclusive month in order. Dates must be valid first-of-month ISO
  dates and start must not exceed end (invalid input returns 422). Rows use the
  ordinary rate read model and membership/asset scope. It includes only routes
  visible in the last month with at least one cost record in the selected range;
  no exchange rate is required. The endpoint is read-only.
  The report shows one route per row with monthly cost groups, disallows edits,
  and listens to the rates room for each selected month so cost and route
  changes refresh the report. Its filters and column layout have a separate
  storage scope from the editable rates table.
  To export the range, post to `/api/logistics/export` with section
  `logisticsRates`, `start` and `end` instead of `month` and `year`.
  Dynamic `report_YYYY_MM_<field>` columns reproduce the grouped month view;
  `rowIds`, when supplied, selects route IDs. The usual export column
  validation and asset scope apply.
  Multi-cell paste uses `PATCH /rates/batch`: the complete batch is validated,
  committed atomically, and recorded as one undo/redo action.
- **Validation** (`rates.py`): the four rub fields and «Загрузка в ТС, т» are
  non-negative decimals with at most two places; the vehicle type must belong to
  the selected transport type through
  `dict.transport_types_vehicle_types` and may be NULL only when that transport
  type has no mappings. The row stores `transport_type_id` + `vehicle_type_id`
  themselves — never the mapping row's id, so that table can key on the
  `(transport_type_id, vehicle_type_id)` PAIR. A row may be deleted (no
  dependents yet): the API journals the delete as an existence action, so undo
  restores the row (with its original `created_at`, keeping the period order)
  and redo removes it again.
- **Roles and access** (`service.py`, `users.py`): the membership role is one of
  `admin` (everything), `reviewer` (reads every rate, never writes),
  `asset_worker` (reads and edits rates only for assets granted in
  `l_user_assets`) and `blocked` (no access). A worker chooses among granted
  assets; a single grant is preselected and may be inferred by the server.
  Rates default to ascending route creation time, with the route ID as a tie-breaker;
  a user's saved sorting takes precedence.
  `user_roles.is_active` is DERIVED from the role (blocked → false), so every
  existing resolver keeps working; an asset worker without a single grant is
  denied at access time — equivalent to blocked, but the admin may save the
  role first and pick the asset afterwards. The users dictionary stays
  admin-only; the reference reads (countries/transport types/orgs/product
  groups) are open to every member because the rates form needs their labels.
  A worker's undo replays only actions on their own assets (the journal is
  already per user).
- **Project/role**: migration `0032_logistics` inserts the `logistics` project
  row (idempotent) and creates the `logistics_price_kind` enum (`INDICATIVE`,
  `PRICE`) the rates table uses. Migrations `0033_logistics_hazard_classes`
  / `0034_logistics_table_prefix` used to create the application-owned
  «Класс опасности» table; `0052_logistics_product_groups` drops it together
  with `l_rates.hazard_class_value` and `l_rates.product`.
  `0035_logistics_rates` creates `l_rates`; `0036_project_roles`
  appends the shared `reviewer`/`blocked` roles to `rm_project_role`;
  `0037_logistics_user_assets` creates `l_user_assets` (the asset grants, with
  an external FK into `dict.orgs`). Application-owned
  logistics tables use the `l_` prefix.
  `just seed-logistics` (idempotent) ensures the project and
  Евтушенко's active admin link — and nothing else; the external `dict`/`raw`
  is never touched. Every logistics endpoint requires a membership; the users
  dictionary and the rate delete require the administrator.
- **Workspace** `front/src/features/logistics/logistics-workspace.tsx`: the main
  «Ставки» tab first, then the read-only dictionaries — «Номенклатура»,
  «Страны», «Субъекты РФ», «Пункты отправки/доставки», «Типы транспорта и подвижного состава», «Активы» — and the admin-only «Пользователи» tab (add a member with
  a role — blocked by default — and, for an asset worker, the asset grants; edit
  the full name and the role; delete after blocking; email is immutable and the
  full name follows Keycloak when it is enabled). Reviewers and asset workers
  can also view the reference dictionaries, but not the users tab. «Ставки» has month/year selects in the toolbar
  (2025–2028, no visible labels), a collaboration room, undo/redo scoped to the
  selected period, and a trailing draft row owned by the section (the generic
  placeholder action is off; the row delete is an explicit action with a
  confirmation dialog). The dictionaries have no collaboration room, no
  undo and no export; their grids keep header filters, sorting, copy and the
  remembered position. The transport tab merges the type cell over its vehicle
  types, the countries tab merges the market cell over its alphabetically
  sorted countries and the «Субъекты РФ» tab merges BOTH district columns over
  each district run (`CellMergePlugin`); a user sorting or any active column
  filter disables the merge. The computed country market is highlighted like a
  calculated column but rendered as text.

## Data model (project «Мэппинги», key `mappings`)

Admin-only project (`/mappings`, table prefix `m_`) for matching a user-entered
value to a product, unit of measure and organization over a date period.

- **Main table** `m_product_mappings` stores a product reference, optional unit,
  organization and inclusive period. Migration 0057 replaces each existing
  group reference with the first product ordered by active status, code and ID.
  It stops transactionally when a referenced group has no product. The
  `mappingsRows` undo history is cleared during migration. Unit options come
  from the selected product and its packaging, with non-NULL conversion
  coefficients. The existing user-value/organization/period uniqueness and
  inclusive overlap policy remain in effect.
- **External dictionaries** are immutable corporate `dict` tables — the app
  only reads them; no migration creates them and no prod seeder writes them.
  `back/src/mappings/dictionaries.py` filters `deleted_at IS NULL` and returns
  `source="external" | "fallback"`: a missing table yields a built-in demo list
  plus a warning banner, while an existing EMPTY table stays empty
  (`external`, no rows). `back/src/external_dict/schema.sql` documents the expected shape;
  `just seed-dev-dict` creates `product_groups`/`products`/`uom` alongside the logistics
  tables in dev/CI only and adds newer columns (including `uom.parent_id`/
  `conv_coeff`) to an existing local fixture; it never drops or deletes rows. `dict.product_groups` also carries a `code`; the UI
  calls the tab «Номенклатура», shows columns «Тип»/«Число вложенных записей»/«Код»/«Наименование»/«Единица измерения», and
  labels a group as «Наименование (код)» in the mapping grid and its picker;
  `is_hazardous`/`tariff_nomenclature char(6)` on the same row feed the logistics rates'
  «Опасный»/«ЕТСНГ». The
  organizations tab is «Активы» and shows the full `dict.orgs` card (`branch` is
  labelled «Ветка», as in «Логистика»; short/long name, ИНН, Russian and
  English prefixes, entry/exit dates); the
  mappings pickers still label an active by `prefix_ru`. The unit tab «Единицы
  измерения» is hierarchical, like «Номенклатура»: `dict.uom.parent_id` is a
  nullable self-reference, and the tab shows «Тип» («Эталонная» when `parent_id`
  is NULL, otherwise «Производная»), «Число вложенных записей», «Код», «Краткое/Полное наименование» and
  the numeric «Коэффициент перевода в эталон» (`dict.uom.conv_coeff`, nullable
  `numeric(9,9)`, shown with all nine decimals). «Тип» has only two values, so
  its header filter is a fixed two-option list with no text search, and it hosts
  the tree expand/collapse control. `itemType` is derived in the backend reader
  so the grid and the Excel export agree. All dict rows expose
  `createdAt`/`updatedAt` as hidden service columns. Every dictionary LIST
  filters `deleted_at IS NULL`; only a label lookup BY ID may show «УДАЛЕНО: …».
  `dict.products` is the third «Мэппинги» table: a
  product catalog with `id`, `code`, `fullname` and a
   `(product_id, uom_id)` pair per product (the dev fixture was extended to
   match). The unit picker offers ONLY units
  listed for the selected group (the `dict.products` fallback list is used when
  the table is absent), and the server rejects a pair that is not listed — the
  same dependency shape as logistics' transport → vehicle types. Pair ids are
  compared as STRINGS, not parsed as UUIDs: corporate dict ids need not be
  UUIDs, and a bad pair is a clear 400 rather than a 500. If the chosen group
  has no units, the unit cell is cleared and locked with a tooltip until a group
  with units is selected.
- **Second table** `m_product_producer_mappings` (migration `0050`):
  `product_id` → `dict.products(id)`, `reseller_id` and `actual_producer_id` →
  `dict.orgs(id)` (all NOT NULL, FKs `ON DELETE RESTRICT`),
  `period_start`/`period_end`, audit trio. `id` stays the PK; the business key
  is UNIQUE on `(product_id, actual_producer_id, period_start, period_end)`.
  A CHECK forbids `reseller_id = actual_producer_id`; a second CHECK keeps
  `period_end > period_start`. Overlap (including touching boundaries) is
  rejected for the same `product_id + actual_producer_id`, on create and on
  every cell edit. The tab is «Мэппинги продуктов и производителей»
  (`mappingsProducers`), placed right after the group-mapping tab; it is a
  full collaborative admin-only form with its own room `rm:mappings:mappingsProducers:`
  and undo scope `mappingsProducers/`. Its columns are «Продукт» (`fullname
  (code)`), «Продавец», «Реальный производитель», both dates and the shared
  service columns; labels are resolved on read, never stored.
- **«Номенклатура» tab** (`mappingsProductGroups` — the section id is kept for
  saved views and export): `GET /api/mappings/dictionaries/nomenclature` merges
  `dict.product_groups` with `dict.products` into one flat read-only tree built
  by `TreeDataPlugin` (registered like `CellMergePlugin`/`InfinityScrollPlugin`).
  Every row projects `id`/`itemType`/`code`/`name`/`parentId`/`uom`/`childCount`; `itemType`
  already holds «Группа»/«Продукт» from the server so the grid, clipboard and
  Excel export agree. `childCount` counts only direct children (products and
  subgroups hanging off a group; grandchildren are ignored), is 0 on products
  and on leaves, and is computed on read — never stored in `dict`. `name` is a
  group's `name` or a product's `fullname` (one sort column), `parentId` is the
  owning group for both (a product hangs off `product_group_id`), and a group's
  `uom` is empty. At every level products come before groups; rows with a
  missing parent become roots. Columns: «Тип» («Группа»/«Продукт»), «Число вложенных записей», «Код»,
  «Наименование», «Единица измерения». The expand/collapse control appears in
  «Тип»/«Код»/«Наименование»; the tree starts fully expanded (owner decision) and
  the arrow points down while open, right while closed. Row numbers follow the
  current tree order (depth-first over rows in the active sort order), so a
  collapse leaves a gap instead of renumbering the rows below. The group-only `product-groups` endpoint remains the main form's
  dropdown source.
- **Access and collaboration:** `resolve_mappings_access` requires an active
  project `admin` link (blocked and missing links are refused); the UI shows a
  placeholder to non-admins. «Пользователи» (`mappingsUsers`, admin room,
  created in the trailing placeholder row, role `admin`/`blocked`,
  self-edit/self-delete refused) is a normal project dictionary like every
  other project's. The main table uses
  full collaboration; the three `dict` dictionaries are `READ_ONLY` (no room,
  no journal, no edits) but exportable — section ids, rooms and undo scopes in
  `docs/COLLAB.md`, grid behaviour in `docs/GRID.md`.
- **Excel:** export only (`POST /api/mappings/export`), no import.
- **Seeds:** `just seed-mappings` / `just seed-docker-mappings` (safe,
  idempotent, gates apply) ensure the project and its admin link;
  `seed_database.py` calls `seed_mappings()` and the test fixture grants the
  test admin the link, so CI needs no extra step.

### Mapping unit choices and nomenclature

The allowed-units endpoint and mapping writes share the active product-unit
and package-unit union. Both paths require an active unit with a non-NULL
conversion coefficient. Zero is valid. Product and unit catalogs preserve
their own rows, and a mapping may omit the unit.
For a product without packaging, the nomenclature reference unit is its product
unit when that unit has no parent, otherwise its parent; it is shown only when
the product unit has a non-NULL conversion coefficient (zero is valid).
The reference quantity is `COALESCE(packaging.count, 1) * conversion coefficient`;
an explicit zero count remains zero.

Mappings nomenclature shows product unit, package, package unit and the
package conversion coefficient with fallback to the product unit coefficient.
Logistics nomenclature uses its own dictionary schema and excludes these
columns from the grid and XLSX. The mapping undo path applies the same
inclusive period overlap rule as ordinary writes. Logistics cost updates and
route deletes share the route lock with undo. Migration 0056 adds delivery
timestamp defaults and removes redundant indexes where uniqueness is verified.

### Route and unit query measurements

A disposable PostgreSQL 19 run used `EXPLAIN (ANALYZE, BUFFERS)` on 200,000
synthetic routes across 40 assets and 120 months. The query used
`period_date <= :month` and ordered by `created_at, id`. Times below are one
sample per combination in milliseconds.

| Scope | Period | `(period_date, org_id)` | `(org_id, period_date)` |
|---|---|---:|---:|
| Admin | Early | 1.688 | 1.460 |
| Admin | Latest | 34.743 | 31.146 |
| One asset | Early | 0.301 | 0.194 |
| One asset | Latest | 6.412 | 2.925 |
| Three assets | Early | 0.247 | 0.194 |
| Three assets | Latest | 4.306 | 4.759 |

Both layouts sorted separately. Keep the existing route index pending a
representative production distribution and repeated measurements. The allowed
units UNION took 0.139 ms on the small dev fixture. Compare production plans
before proposing any external index to the dictionary owner.
`back/src/scripts/explain_backend.py` captures the actual reader queries and
labels scoped route cases separately.

Route countries are resolved from the selected route points on read. Missing points or countries yield empty country and direction cells. Migration 0058 removes the stored country IDs.
