import { afterEach, expect, test } from "bun:test";

import type { RangeArea } from "@revolist/react-datagrid";
import { cleanup, renderHook } from "@testing-library/react";
import { useRef } from "react";

import type { GridRow } from "../grid-config";
import { useGridEnterNavigation } from "../use-grid-enter-navigation";

afterEach(cleanup);

type Harness = {
    grid: HTMLDivElement;
    selectionRangeRef: { current: RangeArea | null };
    applied: Array<{ start: { x: number; y: number }; end: { x: number; y: number } }>;
    updates: Array<RangeArea | null>;
    focusedColType: string;
    rows: GridRow[];
    sourceRows: GridRow[];
    moveRight: boolean;
    pickMovesRight: boolean | undefined;
};

function mountHarness(
    options: {
        colType?: string;
        moveRight?: boolean;
        pinned?: number;
        pickMovesRight?: boolean;
    } = {},
) {
    const grid = document.createElement("div");
    document.body.appendChild(grid);
    Object.defineProperty(grid, "getFocused", {
        value: async () => ({ colType: options.colType ?? "rgCol" }),
        configurable: true,
    });
    const harness: Harness = {
        grid,
        selectionRangeRef: { current: { x: 2, y: 3, x1: 2, y1: 3 } },
        applied: [],
        updates: [],
        focusedColType: options.colType ?? "rgCol",
        rows: [
            { id: "a", rowState: "unchanged", changedFields: [], isDeleted: false },
            { id: "b", rowState: "unchanged", changedFields: [], isDeleted: false },
            {
                id: "c",
                rowState: "new",
                changedFields: [],
                isDeleted: false,
                isPlaceholder: true,
            },
        ],
        sourceRows: [],
        moveRight: options.moveRight ?? true,
        pickMovesRight: options.pickMovesRight,
    };
    const pinned = options.pinned ?? 0;
    const view = renderHook(() => {
        const gridRef = useRef<HTMLDivElement>(grid);
        return useGridEnterNavigation({
            gridRef: gridRef as never,
            gridAdapter: { isTarget: () => true },
            selectionRangeRef: harness.selectionRangeRef,
            applyGridRange: async (start, end) => {
                harness.applied.push({ start, end });
            },
            updateSelectionRange: (range) => harness.updates.push(range),
            getVisibleRows: async () => harness.rows,
            shouldMoveRight: () => harness.moveRight,
            shouldMoveRightForPick:
                harness.pickMovesRight === undefined
                    ? undefined
                    : () => harness.pickMovesRight === true,
            globalRange: (range, colType) =>
                colType === "rgCol" && pinned > 0
                    ? { ...range, x: range.x + pinned, x1: range.x1 + pinned }
                    : range,
            columnCount: 5,
            getSourceRows: async () => harness.sourceRows,
        });
    });
    return { harness, view };
}

function pressEnter(target: EventTarget, init: KeyboardEventInit = {}) {
    const event = new window.KeyboardEvent("keydown", {
        key: "Enter",
        bubbles: true,
        cancelable: true,
        ...init,
    });
    target.dispatchEvent(event);
    return event;
}

type SaveDetail = {
    rgRow: number;
    rgCol: number;
    type: string;
    val: string;
    preventFocus?: boolean;
};

function save(grid: HTMLElement, detail: SaveDetail) {
    const event = new window.CustomEvent("beforecellsave", {
        detail,
        bubbles: true,
        composed: true,
        cancelable: true,
    });
    grid.dispatchEvent(event);
    return event;
}

test("Enter on a selected cell moves the next save one column to the right without preventing default", async () => {
    const { harness } = mountHarness();
    const event = pressEnter(harness.grid);
    expect(event.defaultPrevented).toBe(false);

    const detail: SaveDetail = { rgRow: 3, rgCol: 2, type: "rgRow", val: "x" };
    save(harness.grid, detail);
    await Bun.sleep(0);

    expect(detail.preventFocus).toBe(true);
    expect(harness.applied).toEqual([{ start: { x: 3, y: 3 }, end: { x: 3, y: 3 } }]);
    expect(harness.updates).toEqual([{ x: 3, y: 3, x1: 3, y1: 3 }]);
});

test("a save not preceded by Enter keeps RevoGrid's own focus behaviour", async () => {
    const { harness } = mountHarness();
    const detail: SaveDetail = { rgRow: 3, rgCol: 2, type: "rgRow", val: "x" };
    save(harness.grid, detail);
    await Bun.sleep(0);
    expect(detail.preventFocus).toBeUndefined();
    expect(harness.applied).toEqual([]);
    expect(harness.updates).toEqual([]);
});

test("shift+Enter does not mark the next save", async () => {
    const { harness } = mountHarness();
    pressEnter(harness.grid, { shiftKey: true });
    const detail: SaveDetail = { rgRow: 3, rgCol: 2, type: "rgRow", val: "x" };
    save(harness.grid, detail);
    await Bun.sleep(0);
    expect(detail.preventFocus).toBeUndefined();
    expect(harness.applied).toEqual([]);
});

test("a pinned viewport column is normalized through the grid's colType before advancing", async () => {
    const { harness } = mountHarness({ colType: "rgCol", pinned: 2 });
    pressEnter(harness.grid);
    const detail: SaveDetail = { rgRow: 3, rgCol: 0, type: "rgRow", val: "x" };
    save(harness.grid, detail);
    await Bun.sleep(0);
    expect(harness.applied).toEqual([{ start: { x: 3, y: 3 }, end: { x: 3, y: 3 } }]);
});

test("the last column keeps the selection in place", async () => {
    const { harness } = mountHarness();
    pressEnter(harness.grid);
    const detail: SaveDetail = { rgRow: 3, rgCol: 4, type: "rgRow", val: "x" };
    save(harness.grid, detail);
    await Bun.sleep(0);
    expect(harness.applied).toEqual([]);
    expect(harness.updates).toEqual([]);
    // The edit is still committed — only the follow-up move is skipped.
    expect(detail.preventFocus).toBe(true);
});

test("when shouldMoveRight is false no range is applied", async () => {
    const { harness } = mountHarness({ moveRight: false });
    pressEnter(harness.grid);
    save(harness.grid, { rgRow: 3, rgCol: 2, type: "rgRow", val: "x" });
    await Bun.sleep(0);
    expect(harness.applied).toEqual([]);
    expect(harness.updates).toEqual([]);
});

test("a mouse pick in horizontal mode advances right without an Enter keydown", async () => {
    const { harness } = mountHarness({ pickMovesRight: true });
    const detail: SaveDetail = { rgRow: 3, rgCol: 2, type: "rgRow", val: "x" };
    save(harness.grid, detail);
    await Bun.sleep(0);
    expect(detail.preventFocus).toBe(true);
    expect(harness.applied).toEqual([{ start: { x: 3, y: 3 }, end: { x: 3, y: 3 } }]);
    expect(harness.updates).toEqual([{ x: 3, y: 3, x1: 3, y1: 3 }]);
});

test("a mouse pick in vertical mode keeps RevoGrid's own downward move", async () => {
    const { harness } = mountHarness({ pickMovesRight: false });
    const detail: SaveDetail = { rgRow: 3, rgCol: 2, type: "rgRow", val: "x" };
    save(harness.grid, detail);
    await Bun.sleep(0);
    expect(detail.preventFocus).toBeUndefined();
    expect(harness.applied).toEqual([]);
    expect(harness.updates).toEqual([]);
});

test("with no pick predicate mouse picks are left to RevoGrid", async () => {
    const { harness } = mountHarness();
    const detail: SaveDetail = { rgRow: 3, rgCol: 2, type: "rgRow", val: "x" };
    save(harness.grid, detail);
    await Bun.sleep(0);
    expect(detail.preventFocus).toBeUndefined();
    expect(harness.applied).toEqual([]);
});
