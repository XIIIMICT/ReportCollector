# Accessibility — ReportCollector (C1/C2, 2026-11-28)

This is the **single canonical home** for ReportCollector's accessibility
strategy, automated axe coverage and manual keyboard/focus review. Component
invariants stay in `front/AGENTS.md`; quality commands stay in
`docs/WORKFLOW.md`. The earlier "axe scan / manual WCAG review not performed"
lines in `docs/FRONTEND-AUDIT.md` §8 and §10 are dated historical records and
are intentionally left intact.

**Claims discipline:** the scans below are a regression net for a subset of
WCAG rules. Passing them does **not** mean the application is accessible.
Screen-reader verification is OUT OF SCOPE by maintainer decision (2026-11-28);
automated axe scans and manual keyboard/focus review are the agreed coverage.
Do not claim a screen-reader audit. No assistive-technology or target-hardware
matrix run was performed. Final status (2026-11-28): C1/C2 **DONE**; the FINAL
FULL SMOKE of a CI front image rebuilt from current dev is **53 passed /
0 failed** (§5).

## 1. Tooling decision (maintainer decision C1)

- `@axe-core/playwright@4.14.1` was added as a **development dependency** with
  `bun add --dev @axe-core/playwright` from `front/`; Bun updated `front/bun.lock`.
  It brings `axe-core@4.14.1` with it. **No runtime dependency was added** and
  the production bundle/route assets are unchanged.
- Alternatives considered: `axe-core` with hand-written Playwright
  injection/analysis plumbing (same engine, more maintenance, no benefit);
  `jest-axe`/`vitest-axe` (happy-dom has no layout engine, so `color-contrast`
  is invisible — the exact defect class found here); Lighthouse CI (a whole-page
  score, not a per-state scan of overlays/validation). The official Playwright
  adapter is the smallest maintained option for real-browser state scans.
- Every scan uses tags `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`. axe 4.14.1
  also ships `wcag22aa`, which is deliberately **not** claimed here.
- Shared helper: `front/e2e/helpers/a11y.ts` (`WCAG_TAGS`, `waitForSettledUi`,
  `expectNoWcagViolations`). Scans live in the existing `smoke` spec
  (`front/e2e/smoke.spec.ts`) so the CI discovery guard keeps its ten spec
  basenames. States are reached with deterministic local-auth `.test`
  identities, web-first assertions and synthetic seed data; no `waitForTimeout`
  is used as evidence. `waitForSettledUi` ignores CSS animations whose timing
  is `"auto"` because HeroUI's `ScrollShadow` registers fading keyframes that
  never leave `running` (verified in Chromium); finite-duration overlays must
  still finish.
- **One narrow third-party exception:** RevoGrid's WCAG layer renders a
  bookkeeping `role="row"` with `aria-owns` pointing at header cells in a
  separate virtual tree. axe 4.14.1 reports `aria-required-children` on that
  one generated node even though every referenced id resolves to a real
  `role="columnheader"`. `expectKnownGridOwnershipOnly` asserts this before
  each affected scan, and the helper excludes **only**
  `div[role="row"][aria-rowindex][aria-owns^="revo-a11y-header-"]`. No rule is
  disabled globally and other nodes remain checked.

## 2. Automated coverage, findings and source fixes

Before = first axe 4.14.1 run against this branch's own production build
(local Chromium, light theme); after = the same scan after the fixes below.
The isolated stand at `http://127.0.0.1:16000` was already built from a
slightly ahead source snapshot (its DOM contained equivalent fixes for the
tooltip/scrollbar cases), so source verification used an identical locally
built production server proxied to the same isolated backend; the required
stand runs are recorded in §5.

| State | Before — rule / impact / count | Source fix | After |
|---|---|---|---|
| Authenticated shell + renovation workspace | `aria-command-name` serious ×2; `aria-hidden-focus` serious ×6; `aria-prohibited-attr` serious ×1; `aria-valid-attr-value` critical ×1; `label-content-name-mismatch` serious ×1; RevoGrid `aria-required-children` critical ×1 (documented exception) | Fixes 1–4, 6, 7 below | 0 violations |
| Renovation funnel open | `aria-required-children` critical ×1 (`separator` inside `listbox`) | Fix 5 | 0 |
| Renovation view menu, keyboard-opened | `color-contrast` serious ×2 (3.58:1) | Fix 8 (`--danger`) | 0 |
| Raw-materials movement / prices | Same shared data-grid/toolbar issues as the shell; `color-contrast` serious on unselected tabs (4.03:1, and 2.82:1 mid-transition) and 56 readonly grid cells (4.18:1) | Fixes 1, 3–4, 7–9 | 0 |
| Profile dialog + validation error | `color-contrast` serious ×3 (theme radios 4.03:1, danger button 3.49:1, primary button 4.33:1) | Fixes 8–9 | 0 |
| Narrow viewport (390×844) shell + renovation grid | `button-name` critical ×1 on the avatar-only profile button; same shared-shell issues | Fix 10 | 0 |

### Source fixes (semantic, not rule suppression)

1. **Tooltip anchors.** `Tooltip.Trigger` in `renovation-grid.tsx` and
   `shared/grid/data-grid.tsx` is only a positioning anchor for a
   programmatically opened tooltip. It is now `role="presentation"` with
   `tabIndex={-1}` instead of an unnamed, tabbable `role="button"`.
2. **Hidden alert-dialog anchors.** `ControlledAlertDialog`'s visually hidden
   trigger now uses React Aria's `excludeFromTabOrder` on its inner button, so
   no focusable descendant remains inside `aria-hidden="true"`.
3. **Custom horizontal scrollbar.** The external scroll strip in both grids
   now has `role="group"`, its existing Russian `aria-label`, and `tabIndex=0`
   so the label is legal and keyboard users can scroll it.
4. **Section tab panels.** `shared/grid/section-tabs.tsx` renders a real,
   hidden `Tabs.Panel` per tab with the tab's stable id. React Aria's
   `aria-controls` reference now resolves. The workspace itself stays mounted:
   moving RevoGrid into a panel would change callback/ref identity and the B1
   geometry baseline. This is the RC counterpart of DocMasker's static-panel
   invariant.
5. **Decorative list dividers.** The two separators inside the column-filter
   `ListBox` use HeroUI's `isDecorative` prop (`role="presentation"`); a
   `separator` role is not an allowed listbox child and the dividers carry no
   grouping semantics.
6. **Profile pill name.** Removed `aria-label="Открыть профиль"`: it replaced
   the visible ФИО/email and failed `label-content-name-mismatch`. The button
   is now named by its own visible text (more informative in Russian).
7. **Unselected tab contrast.** `opacity: 0.7` on unselected section tabs was
   removed (2.82:1 after blending). With the darker muted token (below) the
   tabs keep their indicator-based selected state and pass at full opacity.
8. **Token contrast.** Light `--muted` / `--field-placeholder` 55.17% → 50%,
   `--danger` 65.32% → 48%, `--accent` 51.12% → 48%. This closes the tab,
   readonly-grid-cell, theme-radio, danger-button and primary-button findings
   at the palette source. No grid geometry or layout rule changed — B1's
   measurements in `docs/FRONTEND-AUDIT.md` §11 remain the baseline.
9. **Focus indicators.** Chromium showed `outline: none` with a fully
   transparent ring while `data-focus-visible="true"` on the project switcher,
   select triggers and section tabs. They now get an explicit
   `2px solid var(--focus)` outline at 2 px offset; the existing support-link,
   action-bar and view-button indicators were left alone.
10. **Narrow profile button.** `.profile-pill__copy` is clipped visually
    (sr-only) at ≤40rem instead of `display: none`, so the avatar-only button
    keeps its accessible name. No horizontal overflow was introduced.

## 3. Manual keyboard / focus review (Playwright + Chromium, C2)

Walked in a real browser against the isolated stand and the locally built
production server; repeatable scenarios are named tests in
`front/e2e/smoke.spec.ts`, `front/e2e/hover-dropdown.spec.ts`,
`front/e2e/fix-month.spec.ts` and `front/e2e/clipboard.spec.ts`.

| Scenario | Outcome | Evidence |
|---|---|---|
| Tab order reaches every enabled control once, in DOM order | Pass — project switcher → profile pill → support link → version select → block select → section tab → «Вид таблицы» → row-go-to → header funnels; disabled actions are skipped | Keyboard walk in Chromium; `axe + keyboard: action-bar focus, no trap and menu focus return` |
| Visible focus indicator | Pass after fix — project switcher, select triggers and section tabs now compute a 2 px solid outline; support link and action-bar buttons keep their own visible ring | Same test asserts `outlineStyle === "solid"` for each action; computed-style walk after fix |
| No keyboard trap | Pass — Tab from the last action-bar control leaves the bar; Tab from the page's last control reaches the browser chrome | Same test |
| Escape closes overlays/dialogs | Pass — project switcher and «Вид таблицы» menus, column-filter funnel, profile modal and fix-month alert dialog all close on Escape | `fix-month.spec.ts`; new axe/keyboard cases; keyboard walk (focus returned to the project button) |
| Focus enters and returns | Pass — menu focus lands on the selected item; Escape returns it to the trigger, with no focus left in a removed portal | `reduced motion suppresses HeroUI overlay keyframes and keeps keyboard focus`; new profile-dialog case |
| Disabled actions are not operable | Pass — native `disabled` plus guarded handlers; clicking a disabled action opens no dialog, and Ctrl+Delete does not fire | New keyboard case; `action-bar controls keep accessible names and native disabled semantics` |
| Grid shortcuts vs page shortcuts | Pass — Ctrl+A on «Ремонт» leaves the single-cell range unchanged (no whole-form select-all); copy/paste use the grid's own handlers | `renovation single-cell edit persists and Ctrl+A stays disabled`; keyboard walk |
| Loading / success / error without colour alone | Pass — validation is text («Введённые пароли не совпадают.»), the fix dialog spells out its consequence, the import job reports a durable textual result, and the collab bar carries text labels alongside its status dot | New profile-validation scan; `fix-month.spec.ts`; `invalid plan import reports its durable result after reload` |
| Reduced motion | Pass — app-owned transitions compute to `0s`, animations to `none`; HeroUI's own reduced rules stay in the cascade | `reduced-motion disables app-owned transitions`; `reduced motion makes every app-owned animated surface instant` |
| Narrow viewport | Pass — `scrollWidth === clientWidth === 390`, toolbar above the grid without overlap, profile name available to assistive technology while visually clipped | Narrow axe scan; keyboard walk |

HeroUI/React Aria keyboard semantics (roving tab index, Escape dismissal,
modal focus return) are used as supplied; no hand-built ARIA replaced them.
Russian user-facing strings were preserved; only accessible names that were
wrong were corrected.

## 4. What is NOT verified

- **Screen-reader verification is OUT OF SCOPE by maintainer decision
  (2026-11-28); automated axe scans and manual keyboard/focus review are the
  agreed coverage. Do not claim a screen-reader audit.** No NVDA, JAWS,
  VoiceOver or other screen reader was run; names, descriptions and roles were
  checked structurally (automated scans plus the keyboard walk). No
  announcement-order, live-region or reading-experience result is claimed.
- axe cannot judge point-of-view contrast, meaningful reading order, focus
  purpose, or whether an accessible name is useful to a person. The scans are
  not a substitute for the manual review above.
- No target-hardware/browser/assistive-technology matrix was run: all results
  are Chromium on this host with synthetic fixtures.

## 5. Verification summary

- **FINAL FULL SMOKE (2026-11-28, current dev `ed953db`):** the CI front image
  was rebuilt from current dev and the full smoke project was run —
  **53 passed / 0 failed, `EXIT=0`** in 2.2 min. Command:
  `E2E_BASE_URL=http://127.0.0.1:16000 E2E_TEST_PASSWORD=<reserved fixture> KEYCLOAK_ENABLED=false bun run --cwd front test:e2e --project=smoke`.
  This supersedes the 52/53 result recorded below.
- `bun run --cwd front test:e2e --project=smoke smoke.spec.ts -g "axe"`: 5/5
  against a locally built production server of THIS branch (proxied to the
  isolated backend at `127.0.0.1:19000`) and 5/5 against the isolated stand
  `E2E_BASE_URL=http://127.0.0.1:16000`.
- Historical, superseded: full `test:e2e --project=smoke` on the isolated stand
  returned 52/53. The only failure was the raw-materials unselected-tab
  `color-contrast` scan because that stand's front image predated fixes 7/8
  above and was NOT built from this branch (its DOM already contained unrelated
  ahead-of-branch a11y fixes). A repeat run produced the same single failure.
  The cause was the **stale front image, not a product defect**; the
  rebuilt-image run above is the final source evidence.
- A full run against the local branch build cannot validate the collaboration
  cases: the back end's CORS/WS origin is pinned to the stand origin, so the
  editor/collab fixtures there are unavailable. The five axe cases and all
  non-collab flows pass there; this is a stand-configuration limitation, not
  a product regression.
- Playwright discovery: 53 tests / 10 spec files (48 before C1); all ten
  required basenames still present. Positive and simulated-negative guard
  checks were run; no spec was added or renamed.
- No rule was disabled and no assertion was weakened to obtain a green scan.
