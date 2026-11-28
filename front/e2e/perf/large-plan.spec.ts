/**
 * Browser profiling harness for the disposable ~94k-row renovation fixture.
 *
 * Every number produced here is labelled SYNTHETIC (synthetic data) or
 * MEASURED (real Chromium/app/API), never a backend-only or static claim.
 * Run with the dedicated config, never with the smoke project:
 *
 *   E2E_BASE_URL=http://127.0.0.1:15100 E2E_TEST_PASSWORD=… \
 *   RC_PERF_MIN_ROWS=90000 RC_PERF_RUNS=3 \
 *   bunx --no-install playwright test --config=playwright.perf.config.ts
 *
 * Raw JSON reports go to RC_PERF_ARTIFACT_DIR (default: OS temp), never Git.
 */

import { mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { expect, test, type Page, type WebSocketRoute } from "@playwright/test";

import { loginAsTestUser } from "../helpers/test-users";

const ORIGIN = process.env.E2E_BASE_URL ?? "http://127.0.0.1:15100";
const MIN_ROWS = Number(process.env.RC_PERF_MIN_ROWS ?? "90000");
const RUNS = Math.max(1, Number(process.env.RC_PERF_RUNS ?? "3"));
const COLLAB_REPS = Math.max(1, Number(process.env.RC_PERF_COLLAB_REPS ?? "3"));
const ARTIFACT_DIR = process.env.RC_PERF_ARTIFACT_DIR ?? join(tmpdir(), "rc-perf-b1");

interface PerfState {
    longTasks: number[];
    events: Array<{ name: string; duration: number }>;
    reactCommits: number[];
    frames: number[];
    sampling: boolean;
}

interface GridHandle extends HTMLElement {
    getVisibleSource(dimension: string): Promise<Array<Record<string, unknown>>>;
    getColumns(): Promise<Array<{ prop: string }>>;
    scrollToRow(index: number): Promise<void>;
    setCellsFocus(start: { x: number; y: number }, end: { x: number; y: number }): Promise<void>;
    setCellEdit(row: number, prop: string): Promise<void>;
    scrollToColumnProp(prop: string): Promise<void>;
    getSelectedRange(): Promise<{ x: number; y: number; x1: number; y1: number } | null>;
    refresh(): Promise<void>;
}

interface ResourceSample {
    name: string;
    encoded: number;
    decoded: number;
    responseEnd: number;
}

interface NavigationSample {
    domContentLoaded: number;
    loadEventEnd: number;
    responseEnd: number;
}

async function loadedRows(page: Page): Promise<Array<Record<string, unknown>>> {
    return page.evaluate(async () => {
        const element = document.querySelector("revo-grid") as
            | (HTMLElement & { getVisibleSource?: (dimension: string) => Promise<unknown[]> })
            | null;
        if (!element?.getVisibleSource) return [];
        const rows = await element.getVisibleSource("rgRow");
        // InfinityScroll exposes a sparse array of `total` slots; the holes
        // are `{}` objects. Count only rows the plugin actually materialized.
        return rows.filter((row): row is Record<string, unknown> =>
            Boolean(row && typeof row === "object" && ("id" in row || "__id" in row)),
        );
    });
}

async function perfCounts(page: Page): Promise<{
    longTasks: number[];
    reactCommits: number;
    events: Array<{ name: string; duration: number }>;
}> {
    return page.evaluate(() => {
        const state = (window as unknown as Window & { __rcPerf: PerfState }).__rcPerf;
        return {
            longTasks: state.longTasks,
            reactCommits: state.reactCommits.length,
            events: state.events,
        };
    });
}

function median(values: number[]): number {
    if (values.length === 0) return Number.NaN;
    const sorted = [...values].sort((a, b) => a - b);
    const middle = Math.floor(sorted.length / 2);
    return sorted.length % 2 === 1
        ? (sorted[middle] ?? Number.NaN)
        : ((sorted[middle - 1] ?? 0) + (sorted[middle] ?? 0)) / 2;
}

function spread(values: number[]): { min: number; max: number; median: number; n: number } {
    return {
        n: values.length,
        median: Math.round(median(values) * 100) / 100,
        min: Math.round(Math.min(...values) * 100) / 100,
        max: Math.round(Math.max(...values) * 100) / 100,
    };
}

function frameStats(frames: number[]): {
    medianMs: number;
    p95Ms: number;
    over32Ms: number;
    fps: number;
} {
    const deltas = frames.slice(1).map((value, index) => value - (frames[index] ?? value));
    const sorted = [...deltas].sort((a, b) => a - b);
    const total = deltas.reduce((sum, value) => sum + value, 0);
    return {
        medianMs: Math.round(median(deltas) * 100) / 100,
        p95Ms: Math.round((sorted[Math.floor(sorted.length * 0.95)] ?? 0) * 100) / 100,
        over32Ms: deltas.filter((value) => value > 32).length,
        fps: Math.round(((deltas.length - 1) * 1000) / Math.max(1, total)),
    };
}

function report(name: string, payload: unknown): void {
    mkdirSync(ARTIFACT_DIR, { recursive: true });
    writeFileSync(join(ARTIFACT_DIR, `${name}.json`), `${JSON.stringify(payload, null, 2)}\n`);
}

async function install(
    pageOrContext: Page | { addInitScript: Page["addInitScript"] },
): Promise<void> {
    await pageOrContext.addInitScript(() => {
        const state: PerfState = {
            longTasks: [],
            events: [],
            reactCommits: [],
            frames: [],
            sampling: false,
        };
        const target = window as unknown as Window & {
            __rcPerf: PerfState;
            __REACT_DEVTOOLS_GLOBAL_HOOK__?: unknown;
            __rcStartFrames?: () => void;
            __rcStopFrames?: () => number[];
        };
        target.__rcPerf = state;
        const supported = PerformanceObserver.supportedEntryTypes ?? [];
        if (supported.includes("longtask")) {
            new PerformanceObserver((list) => {
                for (const entry of list.getEntries()) state.longTasks.push(entry.duration);
            }).observe({ type: "longtask", buffered: true });
        }
        if (supported.includes("event")) {
            new PerformanceObserver((list) => {
                for (const entry of list.getEntries()) {
                    const timing = entry as PerformanceEventTiming;
                    state.events.push({ name: timing.name, duration: timing.duration });
                }
            }).observe({
                type: "event",
                buffered: true,
                durationThreshold: 16,
            } as unknown as PerformanceObserverInit);
        }
        // React's production build calls the DevTools hook if it exists at
        // module init. We only count commit timestamps: this is NOT a per-fiber
        // render duration, and the report says so.
        target.__REACT_DEVTOOLS_GLOBAL_HOOK__ = {
            supportsFiber: true,
            renderers: new Map(),
            inject: () => 1,
            onCommitFiberRoot: () => {
                state.reactCommits.push(performance.now());
            },
            onPostCommitFiberRoot: () => {},
            onCommitFiberUnmount: () => {},
        };
        const loop = (time: number): void => {
            if (!state.sampling) return;
            state.frames.push(time);
            requestAnimationFrame(loop);
        };
        target.__rcStartFrames = () => {
            state.frames = [];
            state.sampling = true;
            requestAnimationFrame(loop);
        };
        target.__rcStopFrames = () => {
            state.sampling = false;
            return state.frames;
        };
    });
}

async function perfSnapshot(page: Page): Promise<{
    readyAt: number;
    navigation: NavigationSample;
    resources: ResourceSample[];
    longTasks: number[];
    events: Array<{ name: string; duration: number }>;
    reactCommits: number[];
}> {
    return page.evaluate(() => {
        const state = (window as unknown as Window & { __rcPerf: PerfState }).__rcPerf;
        const nav = performance.getEntriesByType("navigation")[0] as
            | PerformanceNavigationTiming
            | undefined;
        const resources: ResourceSample[] = performance
            .getEntriesByType("resource")
            .map((entry) => {
                const timed = entry as PerformanceResourceTiming;
                return {
                    name: timed.name,
                    encoded: timed.encodedBodySize,
                    decoded: timed.decodedBodySize,
                    responseEnd: Math.round(timed.responseEnd),
                };
            });
        return {
            readyAt: Math.round(performance.now()),
            navigation: {
                domContentLoaded: Math.round(nav?.domContentLoadedEventEnd ?? 0),
                loadEventEnd: Math.round(nav?.loadEventEnd ?? 0),
                responseEnd: Math.round(nav?.responseEnd ?? 0),
            },
            resources,
            longTasks: state?.longTasks ?? [],
            events: state?.events ?? [],
            reactCommits: state?.reactCommits ?? [],
        };
    });
}

async function waitForReady(page: Page): Promise<void> {
    await page.waitForFunction(
        () => {
            const element = document.querySelector("revo-grid") as
                | (HTMLElement & { getVisibleSource?: (dimension: string) => Promise<unknown[]> })
                | null;
            if (!element?.getVisibleSource) return false;
            const status = document.querySelector(".form-status")?.textContent ?? "";
            if (!status.includes("Строки:")) return false;
            return element
                .getVisibleSource("rgRow")
                .then((rows) =>
                    rows.some((row) => Boolean(row && typeof row === "object" && "id" in row)),
                );
        },
        undefined,
        { timeout: 120_000 },
    );
}

async function readCellAtPosition(page: Page, position: number, field: string): Promise<string> {
    const response = await page.request.get(
        `/api/renovation/plan/rows?offset=${position - 1}&limit=1`,
    );
    expect(response.ok()).toBe(true);
    const body = (await response.json()) as { rows: Array<{ values: Record<string, unknown> }> };
    return String(body.rows[0]?.values?.[field] ?? "");
}

async function assertFixture(page: Page): Promise<number> {
    const probe = await page.request.get("/api/renovation/plan/rows?offset=0&limit=1");
    expect(probe.ok(), "fixture discovery must use the real app endpoint").toBe(true);
    const body = (await probe.json()) as { total: number };
    expect(body.total, "tiny seed must fail the discovery gate").toBeGreaterThanOrEqual(MIN_ROWS);
    return body.total;
}

// Installed before login so the page's real collaboration socket is routed
// from its first connection; the harness forwards every frame unchanged.
let routedSockets: WebSocketRoute[] = [];

test.beforeEach(async ({ page }) => {
    routedSockets = [];
    await page.routeWebSocket("**/api/ws/**", (route) => {
        const server = route.connectToServer();
        server.onMessage((message) => route.send(message));
        route.onMessage((message) => server.send(message));
        routedSockets.push(route);
    });
    await install(page);
    await loginAsTestUser(page, "admin");
    await assertFixture(page);
});

test("cold and warm navigation to the large plan (MEASURED, SYNTHETIC data)", async ({
    browser,
}) => {
    test.setTimeout(600_000);
    const samples: Array<{
        mode: string;
        run: number;
        snapshot: Awaited<ReturnType<typeof perfSnapshot>>;
    }> = [];
    const warmContext = await browser.newContext({ baseURL: ORIGIN, locale: "ru-RU" });
    const warmPage = await warmContext.newPage();
    await install(warmPage);
    await loginAsTestUser(warmPage, "admin");

    for (let run = 0; run < RUNS; run += 1) {
        await warmPage.goto("/renovation", { waitUntil: "domcontentloaded" });
        await waitForReady(warmPage);
        samples.push({ mode: "warm", run, snapshot: await perfSnapshot(warmPage) });
    }

    for (let run = 0; run < RUNS; run += 1) {
        const context = await browser.newContext({ baseURL: ORIGIN, locale: "ru-RU" });
        const page = await context.newPage();
        await install(page);
        const session = await context.newCDPSession(page);
        await session.send("Network.setCacheDisabled", { cacheDisabled: true });
        await loginAsTestUser(page, "admin");
        await session.send("Network.clearBrowserCache");
        await page.goto("/renovation", { waitUntil: "domcontentloaded" });
        await waitForReady(page);
        samples.push({ mode: "cold", run, snapshot: await perfSnapshot(page) });
        await context.close();
    }
    await warmContext.close();

    const summary = Object.fromEntries(
        ["cold", "warm"].map((mode) => {
            const group = samples.filter((sample) => sample.mode === mode);
            const initial = group.map((sample) =>
                sample.snapshot.resources
                    .filter((resource) => resource.responseEnd <= sample.snapshot.readyAt)
                    .reduce((sum, resource) => sum + resource.encoded, 0),
            );
            return [
                mode,
                {
                    domContentLoadedMs: spread(
                        group.map((sample) => sample.snapshot.navigation.domContentLoaded),
                    ),
                    readyMsFromNavigation: spread(
                        group.map(
                            (sample) =>
                                sample.snapshot.readyAt - sample.snapshot.navigation.responseEnd,
                        ),
                    ),
                    initialEncodedBytes: spread(initial),
                    initialResourceCount: spread(
                        group.map(
                            (sample) =>
                                sample.snapshot.resources.filter(
                                    (resource) => resource.responseEnd <= sample.snapshot.readyAt,
                                ).length,
                        ),
                    ),
                    // Assets are split at DOMContentLoaded, not at readiness:
                    // the workspace's async grid chunks can finish before the
                    // first sparse row is observable.
                    jsCssBeforeDcl: spread(
                        group.map((sample) =>
                            sample.snapshot.resources
                                .filter(
                                    (resource) =>
                                        resource.responseEnd <=
                                            sample.snapshot.navigation.domContentLoaded &&
                                        /\.(?:js|css)(?:\?|$)/.test(resource.name),
                                )
                                .reduce((sum, resource) => sum + resource.encoded, 0),
                        ),
                    ),
                    jsCssAfterDcl: spread(
                        group.map((sample) =>
                            sample.snapshot.resources
                                .filter(
                                    (resource) =>
                                        resource.responseEnd >
                                            sample.snapshot.navigation.domContentLoaded &&
                                        /\.(?:js|css)(?:\?|$)/.test(resource.name),
                                )
                                .reduce((sum, resource) => sum + resource.encoded, 0),
                        ),
                    ),
                    largestJsCss: (
                        samples.find((sample) => sample.mode === mode)?.snapshot.resources ?? []
                    )
                        .filter((resource) => /\.(?:js|css)(?:\?|$)/.test(resource.name))
                        .sort((left, right) => right.encoded - left.encoded)
                        .slice(0, 4)
                        .map((resource) => ({
                            name: resource.name.split("/").pop(),
                            encoded: resource.encoded,
                        })),
                    longTasksPerRun: group.map((sample) => sample.snapshot.longTasks.length),
                    reactCommitCount: group.map((sample) => sample.snapshot.reactCommits.length),
                },
            ];
        }),
    );
    report("navigation", { label: "MEASURED (synthetic fixture)", samples, summary });
    expect(summary).toHaveProperty("cold");
    expect(summary).toHaveProperty("warm");
});

test("large-plan scroll, selection, edit, copy and paste (MEASURED + assertions)", async ({
    page,
}) => {
    test.setTimeout(600_000);
    await grantClipboard(page);
    await page.goto("/renovation", { waitUntil: "domcontentloaded" });
    await waitForReady(page);
    const total = await assertFixture(page);

    const scroll: Array<Record<string, unknown>> = [];
    let previousWindow = -1;
    for (const position of [1, 25_000, 50_000, total - 100]) {
        const beforePerf = await perfCounts(page);
        await page.evaluate(() => {
            (window as Window & { __rcStartFrames?: () => void }).__rcStartFrames?.();
        });
        // A single scrollToRow can be swallowed while the grid settles (the
        // app's own jump helper retries for the same reason). Poll an
        // observable window boundary instead of an arbitrary timeout.
        await expect
            .poll(
                async () => {
                    await page.evaluate(async (target) => {
                        const element = document.querySelector("revo-grid") as GridHandle;
                        await element.scrollToRow(target - 1);
                    }, position);
                    const rows = await loadedRows(page);
                    const positions = rows
                        .map((row) => Number(row.position))
                        .filter((value) => Number.isFinite(value) && value > 0);
                    const lowest =
                        positions.length > 0 ? Math.min(...positions) : Number.POSITIVE_INFINITY;
                    return Math.abs(lowest - position);
                },
                { timeout: 120_000, intervals: [500, 1000] },
            )
            .toBeLessThanOrEqual(300);
        const frames = await page.evaluate(() => {
            const state = (window as unknown as Window & { __rcPerf: PerfState }).__rcPerf;
            return (
                (window as Window & { __rcStopFrames?: () => number[] }).__rcStopFrames?.() ??
                state.frames
            );
        });
        const rows = await loadedRows(page);
        const first = Number(
            rows
                .map((row) => Number(row.position))
                .filter((value) => Number.isFinite(value) && value > 0)
                .reduce((lowest, value) => Math.min(lowest, value), Number.POSITIVE_INFINITY),
        );
        expect(first, "the Infinity Scroll window must actually move").not.toBe(previousWindow);
        previousWindow = first;
        const afterPerf = await perfCounts(page);
        scroll.push({
            requestedPosition: position,
            firstLoadedPosition: first,
            loadedRows: rows.length,
            frames: frameStats(frames),
            longTasksDelta: afterPerf.longTasks.length - beforePerf.longTasks.length,
            longTaskMsDuring: spread(afterPerf.longTasks.slice(beforePerf.longTasks.length)),
            reactCommitsDelta: afterPerf.reactCommits - beforePerf.reactCommits,
        });
    }

    const interactionBefore = await perfCounts(page);
    const columns = await page.evaluate(async () => {
        const element = document.querySelector("revo-grid") as GridHandle;
        return (await element.getColumns()).map((column) => column.prop);
    });
    const columnIndex = columns.indexOf("process_position");
    expect(columnIndex).toBeGreaterThanOrEqual(0);
    await page.evaluate(async () => {
        const element = document.querySelector("revo-grid") as GridHandle;
        await element.scrollToColumnProp("process_position");
    });
    const dataCells = page.locator(
        'revogr-viewport-scroll.rgCol revogr-data .rgCell[role="gridcell"]:not(.renovation-grid__summary-cell)',
    );
    await expect(dataCells.first()).toBeVisible({ timeout: 60_000 });
    const rowIndex = Number(await dataCells.first().getAttribute("data-rgrow"));
    expect(Number.isFinite(rowIndex)).toBe(true);
    // Data cells in the scrolling viewport carry only `data-rgrow` (the
    // absolute grid index); resolve the id through the sparse source.
    const rowId = await page.evaluate(async (index) => {
        const element = document.querySelector("revo-grid") as GridHandle;
        const source = await element.getVisibleSource("rgRow");
        return String(source[index]?.id ?? "");
    }, rowIndex);
    expect(rowId.length, "the selected row must exist in the sparse source").toBeGreaterThan(2);
    // A real pointer click emits `setrange`, so the workspace selection ref,
    // footer label and presence see the same range; setCellsFocus alone only
    // updates RevoGrid's own store (documented landmine).
    await dataCells.first().click();
    await expect(page.locator(".form-status__selection")).toContainText(
        `столбец ${columnIndex + 1}`,
        { timeout: 30_000 },
    );
    const interaction: Record<string, unknown> = {};
    interaction.selectionLabel = await page.locator(".form-status__selection").innerText();

    const edited = `B1 edit ${Date.now()}`;
    await page.evaluate(
        ({ y, prop }) => {
            const element = document.querySelector("revo-grid") as GridHandle;
            void element.setCellEdit(y, prop);
        },
        { y: rowIndex, prop: "process_position" },
    );
    const editor = page.locator("revogr-edit input, revogr-edit textarea").first();
    await expect(editor).toBeFocused();
    const editResponse = page.waitForResponse(
        (response) =>
            response.url().includes("/api/renovation/plan?") &&
            response.request().method() === "PATCH",
        { timeout: 60_000 },
    );
    await editor.fill(edited);
    await editor.press("Enter");
    expect((await editResponse).ok()).toBe(true);
    await expect
        .poll(() => readCellAtPosition(page, rowIndex + 1, "process_position"), {
            timeout: 60_000,
        })
        .toBe(edited);
    interaction.singleCellEdit = { rowId, position: rowIndex + 1, applied: true };

    const sentinel = `B1-sentinel-${Date.now()}`;
    await page.evaluate((text) => navigator.clipboard.writeText(text), sentinel);
    // Re-establish a real selection after the editor commit: focus/selection
    // can move during the refresh, and `setCellsFocus` alone does not publish
    // the range to the workspace's copy handler.
    await page
        .locator(
            `revogr-viewport-scroll.rgCol revogr-data .rgCell[data-rgrow="${rowIndex}"][role="gridcell"]`,
        )
        .first()
        .click({ timeout: 30_000 });
    await expect(page.locator(".form-status__selection")).toContainText(`строка ${rowIndex + 1}`, {
        timeout: 30_000,
    });
    await page.keyboard.press("Control+C");
    // The clipboard write is asynchronous; the sentinel disappearing proves
    // the app's copy handler ran (not merely that a previous value lingered).
    await expect
        .poll(() => page.evaluate(() => navigator.clipboard.readText()), { timeout: 10_000 })
        .not.toBe(sentinel);
    const copy = await page.evaluate(() => navigator.clipboard.readText());
    expect(copy.length).toBeGreaterThan(0);
    interaction.cellCopy = { bytes: copy.length, replacedSentinel: true };

    const pasted = `B1 paste ${Date.now()}`;
    await page.evaluate((text) => navigator.clipboard.writeText(text), `${pasted}\n`);
    const pasteResponse = page.waitForResponse(
        (response) =>
            response.url().includes("/api/renovation/plan?") &&
            response.request().method() === "PATCH",
        { timeout: 60_000 },
    );
    await page.keyboard.press("Control+V");
    const pastedResponse = await pasteResponse;
    expect(pastedResponse.ok()).toBe(true);
    const pasteBody = (await pastedResponse.request().postDataJSON()) as {
        updates: Array<{ value: unknown }>;
    };
    expect(pasteBody.updates.some((update) => String(update.value) === pasted)).toBe(true);
    await expect
        .poll(
            async () =>
                page.evaluate(async (value) => {
                    const element = document.querySelector("revo-grid") as GridHandle;
                    const source = await element.getVisibleSource("rgRow");
                    return source.some((row) => row && Object.values(row).includes(value));
                }, pasted),
            { timeout: 60_000 },
        )
        .toBe(true);
    interaction.singleCellPaste = { rowId, appliedUpdates: pasteBody.updates.length };

    const rangePasted = `B1 range ${Date.now()}`;
    await page.evaluate(
        (text) => navigator.clipboard.writeText(text),
        `${rangePasted}\t${rangePasted}\n`,
    );
    const rowCells = page.locator(
        `revogr-viewport-scroll.rgCol revogr-data .rgCell[role="gridcell"][data-rgrow="${rowIndex}"]`,
    );
    await rowCells.first().click({ timeout: 30_000 });
    await rowCells.nth(1).click({ modifiers: ["Shift"], timeout: 30_000 });
    const selectedRange = await page.evaluate(async () => {
        const element = document.querySelector("revo-grid") as GridHandle;
        return element.getSelectedRange();
    });
    expect(selectedRange, "shift-click must produce a real multi-cell range").not.toBeNull();
    interaction.rangeWidth = (selectedRange?.x1 ?? 0) - (selectedRange?.x ?? 0) + 1;
    expect(interaction.rangeWidth).toBeGreaterThanOrEqual(2);
    const rangeResponse = page.waitForResponse(
        (response) =>
            response.url().includes("/api/renovation/plan?") &&
            response.request().method() === "PATCH",
        { timeout: 60_000 },
    );
    await page.keyboard.press("Control+V");
    const rangeBody = (await (await rangeResponse).request().postDataJSON()) as {
        updates?: unknown[];
    };
    expect(Array.isArray(rangeBody.updates) ? rangeBody.updates.length : 0).toBeGreaterThanOrEqual(
        2,
    );
    interaction.rangePasteCells = Array.isArray(rangeBody.updates) ? rangeBody.updates.length : 0;

    const rowHeader = page.locator(
        `revogr-row-headers .rgCell[data-rgrow="${rowIndex}"] button, revogr-row-headers .rgCell[data-rgrow="${rowIndex + 1}"] button`,
    );
    const rowSentinel = `row-header-sentinel-${Date.now()}`;
    await page.evaluate((text) => navigator.clipboard.writeText(text), rowSentinel);
    await rowHeader.first().click({ timeout: 30_000 });
    await expect(page.locator(".form-status__selection")).toContainText("Выделено", {
        timeout: 30_000,
    });
    await page.keyboard.press("Control+C");
    const afterRowCopy = await page.evaluate(() => navigator.clipboard.readText());
    // Contract observation, not a silent pass: the plan grid's `copySelection`
    // builds TSV from the CELL range only. Row-header copy lives in the raw-
    // materials grid (`grid-clipboard.ts::rowsForSelectedIds`), whose fixture
    // has 67 assets / 134 movements, so it cannot be measured at 94k here.
    interaction.rowHeaderCopy = {
        planGridSupportsIt: afterRowCopy !== rowSentinel,
        note:
            afterRowCopy === rowSentinel
                ? "NOT SUPPORTED in the plan grid (cell-range copy only); rowsForSelectedIds is raw-materials-only"
                : "copied",
    };

    const interactionAfter = await perfCounts(page);
    interaction.longTasks = {
        count: interactionAfter.longTasks.length - interactionBefore.longTasks.length,
        ms: spread(interactionAfter.longTasks.slice(interactionBefore.longTasks.length)),
    };
    interaction.eventDurationsMs = {
        label: "PerformanceEventTiming.duration (not a full INP attribution)",
        summary: spread(
            interactionAfter.events
                .slice(interactionBefore.events.length)
                .filter((event) => event.duration > 16)
                .map((event) => event.duration),
        ),
    };
    interaction.reactCommitsDelta = interactionAfter.reactCommits - interactionBefore.reactCommits;
    report("interactions", {
        label: "MEASURED + SYNTHETIC",
        totalServerRows: total,
        scroll,
        interaction,
    });
});

test("collaboration cell-value application at 1k and 10k (SYNTHETIC WS frames)", async ({
    page,
}) => {
    test.setTimeout(600_000);
    await page.goto("/renovation", { waitUntil: "domcontentloaded" });
    await waitForReady(page);
    await expect(page.locator(".form-status__dot--online")).toBeVisible({ timeout: 60_000 });
    expect(routedSockets.length, "the real collaboration socket must be connected").toBeGreaterThan(
        0,
    );
    const route = routedSockets[0];
    expect(route).toBeDefined();

    const meta = (await (await page.request.get("/api/renovation/meta")).json()) as {
        fields?: Array<{ dbName: string; isCalculated?: boolean; isReadOnly?: boolean }>;
    };
    const fields = (meta.fields ?? [])
        .filter((field) => !field.isReadOnly && field.dbName !== "__assetName")
        .map((field) => field.dbName);
    expect(fields.length).toBeGreaterThan(20);
    const rows = (await loadedRows(page)).filter((row) => row.id).map((row) => String(row.id));
    expect(rows.length).toBeGreaterThanOrEqual(100);

    const results: Array<Record<string, unknown>> = [];
    const samplesByCount: Record<string, number[]> = { "1000": [], "10000": [] };
    for (let repetition = 0; repetition < COLLAB_REPS; repetition += 1) {
        for (const count of [1_000, 10_000]) {
            const marker = `B1-${count}-${Date.now()}-${repetition}`;
            const targets: Array<{
                rowId: string;
                field: string;
                value: string;
                revision: number;
            }> = [];
            for (let index = 0; index < count; index += 1) {
                const field = fields[index % fields.length] ?? "process_position";
                targets.push({
                    rowId: rows[index % rows.length] ?? rows[0] ?? "",
                    field,
                    value: `${marker}-${index}`,
                    revision: 1000 + index,
                });
            }
            const beforePerf = await perfCounts(page);
            const started = Date.now();
            for (const target of targets) {
                // One real `cell:changed` frame per received value: the client's
                // handler is the same code path a REST edit produces. Sending is
                // serialized through Playwright's WS route and included in latency.
                (route as WebSocketRoute).send(
                    JSON.stringify({
                        type: "cell:changed",
                        section: "renovationPlan",
                        reportMonth: null,
                        rowId: target.rowId,
                        field: target.field,
                        value: target.value,
                        revision: target.revision,
                        actionId: 0,
                        user: { userId: "fixture", name: "Fixture", email: "fixture@example.ru" },
                        at: new Date().toISOString(),
                    }),
                );
            }
            const sample = targets.slice(0, 10);
            await page.waitForFunction(
                (expected) => {
                    const cells = expected as Array<{
                        rowId: string;
                        field: string;
                        value: string;
                    }>;
                    const element = document.querySelector("revo-grid") as
                        | (HTMLElement & {
                              getVisibleSource?: (dimension: string) => Promise<unknown[]>;
                          })
                        | null;
                    if (!element?.getVisibleSource) return false;
                    return element.getVisibleSource("rgRow").then((loaded) => {
                        const byId = new Map(
                            loaded
                                .filter((row): row is Record<string, unknown> =>
                                    Boolean(row && typeof row === "object"),
                                )
                                .map((row) => [String(row.id), row]),
                        );
                        return cells.every(
                            (cell) => byId.get(cell.rowId)?.[cell.field] === cell.value,
                        );
                    });
                },
                sample,
                { timeout: 120_000 },
            );
            const ms = Date.now() - started;
            const afterPerf = await perfCounts(page);
            results.push({
                repetition,
                receivedValues: count,
                applyToObservableMs: ms,
                longTasksDelta: afterPerf.longTasks.length - beforePerf.longTasks.length,
                reactCommitsDelta: afterPerf.reactCommits - beforePerf.reactCommits,
                sampleVerified: sample.length,
            });
            samplesByCount[String(count)]?.push(ms);
        }
    }
    report("collaboration", {
        label: "SYNTHETIC WS frames into the real workspace (apply latency includes Playwright IPC)",
        repetitions: COLLAB_REPS,
        summary: Object.fromEntries(
            [1_000, 10_000].map((count) => [count, spread(samplesByCount[String(count)] ?? [])]),
        ),
        results,
    });
});

async function grantClipboard(page: Page): Promise<void> {
    await page
        .context()
        .grantPermissions(["clipboard-read", "clipboard-write"], { origin: ORIGIN });
}

test("heap after repeated navigation and workspace teardown (MEASURED)", async ({ page }) => {
    test.setTimeout(600_000);
    const session = await page.context().newCDPSession(page);
    const heap = async (): Promise<number> => {
        const { metrics } = await session.send("Performance.getMetrics");
        return metrics.find((metric) => metric.name === "JSHeapUsedSize")?.value ?? Number.NaN;
    };
    await session.send("Performance.enable");
    await page.goto("/renovation", { waitUntil: "domcontentloaded" });
    await waitForReady(page);
    const samples: number[] = [];
    for (let index = 0; index < RUNS; index += 1) {
        await page.goto("/raw-materials", { waitUntil: "domcontentloaded" });
        await expect(page.locator("revo-grid").first()).toBeVisible();
        await page.goto("/renovation", { waitUntil: "domcontentloaded" });
        await waitForReady(page);
        samples.push(await heap());
    }
    report("heap", {
        label: "MEASURED (JSHeapUsedSize via CDP; browser GC is not forced)",
        samplesBytes: samples,
        summary: spread(samples),
        deltaLastMinusFirst: (samples.at(-1) ?? 0) - (samples[0] ?? 0),
    });
    expect(samples.length).toBe(RUNS);
});
