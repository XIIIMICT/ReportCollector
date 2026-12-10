# Renovation legacy port evidence

These notes describe the desktop port. Current workflow, permissions and grid
behavior are documented in `docs/ARCHITECTURE.md`, `docs/COLLAB.md` and
`docs/GRID.md`. Import and export contracts are in `docs/DATA-JOBS.md`.

## Workbook evidence

The real validation fixture had sheet `РБ_2027_БСК`, 74,188 physical rows by 37 columns (two header rows and 74,186 data rows). All 74,186 rows imported successfully in the isolated legacy test. Of 216 application fields, 110 were calculated; the XLSB supplied 26 of the 106 input fields, leaving 80 input fields empty. See the full [`real-xlsb-validation.md`](../../ReportCollector-Renovation/outputs/real-data-analysis/real-xlsb-validation.md).

## Renovation ID

The legacy generator is disabled. The current plan imports or manually edits
`work_or_repair_code`. The historical identifier format was:

```text
Year_LegalEntityCode_DirectionCode_RepairObjectCode_AdditionalNumbering
```

Examples:

- `2027_BSKR_1.1.1._1382467_01`
- `2027_BSKR_1.1.1._Кор-И101_00`
- `2027_BSKR_1.1.1._10.2.44.7_00`

Rules:

- Preserve an existing non-empty ID; generated IDs are not silently regenerated after source-field edits.
- Year comes from the work start date.
- Legal entity code is an official four-letter code, not a guessed transliteration plus `R`.
- Direction code has a form such as `1.1.1.` (including the trailing dot after normalization).
- Repair-object precedence is: improvement project code; otherwise a seven-digit defect statement number; otherwise — when no defect statement is present — the free-text «корректировка» (col_218); if neither a defect statement nor a correction is given, the repair-object component is empty (`<NULL>`). The former «technological position + abbreviated work type + Russian month» composite is no longer generated.
- Additional numbering defaults to `00`; an explicit suffix must be two digits.
- A missing required component is rendered in the composite ID as the literal `<NULL>` in that component's place (e.g. `2027_BSKR_<NULL>_1382467_00`) — never a placeholder in the missing source cell itself. The composed field (col_003) always carries a string; `missing_components` in the result keeps the list for data-quality follow-up.

Official legal entity codes currently captured in the legacy configuration are `BSKR`, `BSZR`, `KSZR`, `TIAF`, `SNHZ`, `KUCH`, `VOZR`, `MFKR`, `MDRU`, `SXRU`, `DGOK`, `MINU`, `ASHK`, `HIMR`, `NHDR`, `SNAB`, and `NHRS`.

Known work-type abbreviations and the «technology position + work type + month» object-code rule above are **legacy**: the port used them only for the former no-defect composite, which is no longer generated (see Rules). They are kept only in `renovation_id.py` as dormant helpers for reference.

Python port and regression tests: `back/src/renovation/renovation_id.py` and `back/tests/test_renovation_id.py`.

### Unresolved source data

The real XLSB contains textual `Функциональное направление` but no authoritative mapping to a direction code such as `1.1.1.`. Consequently every real row currently lacks that ID component. Obtain and model a reference mapping from functional direction (or another authoritative source attribute) to direction code.

The last nine aggregate rows also lack both a defect statement number and a technological position, so the repair-object component needs a separate service/object-code rule. Future improvement-project rows require an authoritative project-code source. Repeated defect statements require an explicit source for the two-digit additional number; otherwise `00` remains the default.

Do not hide these gaps by guessing. Keep the missing component as the literal `<NULL>` inside the composed ID until an approved mapping or rule exists (RESOLVED 2026-08-19: `<NULL>` in the composite field, not `NULL`, not `<УГАДАЙТЕ>`), and keep incomplete IDs queryable for data-quality follow-up.

The correction column `col_218` belonged to the legacy schema and has since been removed.

## Legacy source map

| Concern | Reference |
|---|---|
| Form, assets, references, blocks, fields | [`src-tauri/resources/renovation-form.json`](../../ReportCollector-Renovation/src-tauri/resources/renovation-form.json) |
| ID generation and tests | [`src-tauri/src/renovation_id.rs`](../../ReportCollector-Renovation/src-tauri/src/renovation_id.rs) |
| Import/export and real XLSB tests | [`src-tauri/src/spreadsheet.rs`](../../ReportCollector-Renovation/src-tauri/src/spreadsheet.rs) |
| Permissions, calculations, workflow | [`src-tauri/src/db.rs`](../../ReportCollector-Renovation/src-tauri/src/db.rs) |
| Undo/redo implementation | [`src-tauri/src/history.rs`](../../ReportCollector-Renovation/src-tauri/src/history.rs) |
| Legacy schema and constraints | [`docs/schema.sql`](../../ReportCollector-Renovation/docs/schema.sql) |
| Real workbook findings | [`outputs/real-data-analysis/real-xlsb-validation.md`](../../ReportCollector-Renovation/outputs/real-data-analysis/real-xlsb-validation.md) |
| Last desktop release notes | [`outputs/release-v6-2026-08-03/README.md`](../../ReportCollector-Renovation/outputs/release-v6-2026-08-03/README.md) |
| Frontend workspace/grid reference | [`src/components`](../../ReportCollector-Renovation/src/components) and [`src/grid`](../../ReportCollector-Renovation/src/grid) |

## Legacy port evidence

The ID port preserves a supplied ID byte-for-byte. Missing required components
produce `<NULL>` in the generated ID and are reported separately. See
`back/src/renovation/renovation_id.py` for the activation flag.

The original formula port evaluated fields in dependency order, used finite
f64 literals, integer-day date arithmetic and rounding to the declared precision.
Current arithmetic and its evidence are in `docs/DATA-JOBS.md`.

The original handoff left workbook ownership/versioning and reference-value
scope for product review. Source-data gaps are recorded under “Unresolved source data”.
