import { afterEach, expect, test } from "bun:test";

import { act, cleanup, renderHook, waitFor } from "@testing-library/react";

import type { ExportColumn } from "@/shared/grid/grid-config";

import { useTableExport } from "../use-table-export";

afterEach(cleanup);

test.each(["visible", "all"] as const)(
    "export %s preserves the grid's merge suppression",
    async (mode) => {
        const seen: boolean[] = [];
        const grid = {
            current: {
                getExportState: async () => ({
                    columns: COLUMNS,
                    rowIds: VISIBLE,
                    mergeRows: false,
                }),
            },
        };
        const { result } = renderHook(() =>
            useTableExport({
                gridRef: grid,
                fileName: () => "table.xlsx",
                request: async (view) => {
                    seen.push(view.mergeRows);
                    return new Blob();
                },
            }),
        );
        act(() => result.current.exportTable(mode));
        await waitFor(() => expect(seen).toEqual([false]));
    },
);

/**
 * The callback must keep ONE identity across renders.
 *
 * Sections publish it from an effect (`onExportState({ pending, onExport })`) and
 * the workspace stores the fresh object, so an unstable `exportTable` closes a
 * loop: publish → workspace re-renders → section re-renders → new callback →
 * publish again. That is «Maximum update depth exceeded», which took the
 * «Предприятия» and «Пользователи» tabs of «Ремонт» down; the call sites pass
 * `fileName` and `request` inline, so they are new objects on every render.
 */
test("exportTable keeps one identity while its inputs change every render", () => {
    const grid = {
        current: { getExportState: async () => ({ columns: COLUMNS, rowIds: [] }) },
    };
    const { result, rerender } = renderHook(
        ({ tick }: { tick: number }) =>
            useTableExport({
                gridRef: grid,
                // Inline on purpose — a new function every render, like the call sites.
                fileName: () => `table-${tick}.xlsx`,
                request: async () => new Blob(),
            }),
        { initialProps: { tick: 0 } },
    );

    const first = result.current.exportTable;
    rerender({ tick: 1 });
    rerender({ tick: 2 });
    expect(result.current.exportTable).toBe(first);
});

const COLUMNS: ExportColumn[] = [
    { key: "product", headerPath: ["Продукция"], width: 40, numberFormat: null },
];
// The grid reports the rows it SHOWS — already filtered and sorted by it.
const VISIBLE = ["row-c", "row-a"];

function gridRef() {
    return {
        current: {
            getExportState: async () => ({ columns: COLUMNS, rowIds: VISIBLE }),
        },
    };
}

/**
 * The guard for the bug this hook was extracted for: «Реализация» quietly
 * exported the WHOLE view in «видимая» mode, because its call site threw the
 * mode away. Every grid shares this one implementation, so the rule is tested
 * once and cannot silently drift again.
 */
test("«видимая» exports the grid's rows in the grid's own order", async () => {
    const seen: Array<{ columns: unknown; rowIds: string[] | null }> = [];
    const { result } = renderHook(() =>
        useTableExport({
            gridRef: gridRef(),
            fileName: (mode) => `${mode}.xlsx`,
            request: async (view) => {
                seen.push({ columns: view.columns, rowIds: view.rowIds });
                return new Blob();
            },
        }),
    );

    act(() => {
        result.current.exportTable("visible");
    });

    await waitFor(() => expect(seen).toHaveLength(1));
    // The exact set AND the exact order the grid reported — not re-sorted, not
    // re-read from the server.
    expect(seen[0]!.rowIds).toEqual(VISIBLE);
});

test("«вся таблица» sends no row ids, and never the visible ones", async () => {
    const seen: Array<string[] | null> = [];
    const { result } = renderHook(() =>
        useTableExport({
            gridRef: gridRef(),
            fileName: () => "all.xlsx",
            request: async (view) => {
                seen.push(view.rowIds);
                return new Blob();
            },
        }),
    );

    act(() => {
        result.current.exportTable("all");
    });

    await waitFor(() => expect(seen).toHaveLength(1));
    // `null`, NOT the visible list: the server falls back to the whole view.
    // An empty array would mean "no rows".
    expect(seen[0]).toBeNull();
});

test("the file name is built for the mode that was asked for", async () => {
    const names: string[] = [];
    const { result } = renderHook(() =>
        useTableExport({
            gridRef: gridRef(),
            fileName: (mode) => `table-${mode}.xlsx`,
            request: async (_view, fileName) => {
                names.push(fileName);
                return new Blob();
            },
        }),
    );

    act(() => {
        result.current.exportTable("visible");
    });
    await waitFor(() => expect(names).toHaveLength(1));

    act(() => {
        result.current.exportTable("all");
    });
    await waitFor(() => expect(names).toHaveLength(2));

    expect(names).toEqual(["table-visible.xlsx", "table-all.xlsx"]);
});

test("a request failure still releases the pending state", async () => {
    const { result } = renderHook(() =>
        useTableExport({
            gridRef: gridRef(),
            fileName: () => "t.xlsx",
            request: async () => {
                throw new Error("boom");
            },
        }),
    );

    act(() => {
        result.current.exportTable("visible");
    });

    // The error is surfaced by `runTableExport` (a toast); the hook's part of
    // the contract is that the button does not stay stuck in "exporting".
    await waitFor(() => expect(result.current.pending).toBe(false));
});

/**
 * A durable job's file URL streams the growing workbook. The browser must open
 * the download on the first 202 — waiting for `status === "done"` made even a
 * small БСК-only plan look frozen for the whole queue/metadata latency, with no
 * progress hint at all.
 */
test("a job export hands the streaming URL to the browser immediately", async () => {
    const originalClick = HTMLAnchorElement.prototype.click;
    const originalFetch = globalThis.fetch;
    const clicked: string[] = [];
    HTMLAnchorElement.prototype.click = function () {
        clicked.push(this.href);
    };
    globalThis.fetch = Object.assign(
        async () =>
            Response.json({
                id: "job-1",
                status: "done",
                progress: 1,
                total: 1,
                fileName: "plan.xlsx",
                error: null,
            }),
        { preconnect: originalFetch.preconnect },
    );
    try {
        const { result } = renderHook(() =>
            useTableExport({
                gridRef: gridRef(),
                fileName: () => "plan.xlsx",
                request: async () => ({
                    fileUrl: "/api/renovation/plan/export/jobs/job-1/file",
                    jobsBaseUrl: "/api/renovation/plan/export/jobs",
                    job: { id: "job-1", fileName: "plan.xlsx" },
                }),
            }),
        );
        act(() => result.current.exportTable("all"));
        await waitFor(() => expect(clicked).toHaveLength(1));
        expect(clicked[0]).toBe("/api/renovation/plan/export/jobs/job-1/file");
        // The status poll still finishes the flow, but never starts a 2nd download.
        await waitFor(() => expect(result.current.pending).toBe(false));
        expect(clicked).toHaveLength(1);
    } finally {
        HTMLAnchorElement.prototype.click = originalClick;
        globalThis.fetch = originalFetch;
    }
});
