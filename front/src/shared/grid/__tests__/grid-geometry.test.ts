import { expect, test } from "bun:test";

import type { ColumnDescriptor } from "../grid-config";
import {
    collectFunnelPositions,
    headerHeightForLines,
    sameFunnelPositions,
    sameUnhideButtons,
    shouldMeasureHeaderWrap,
    type FunnelPosition,
    type UnhideButton,
} from "../grid-geometry";

function rect(top: number, left: number, height: number, right: number): DOMRect {
    return { top, left, height, right, bottom: top + height, width: right - left } as DOMRect;
}

function cell(prop: string | null, bounds: DOMRect): HTMLElement {
    const node = document.createElement("div");
    node.className = "rgHeaderCell";
    if (prop !== null) {
        const label = document.createElement("span");
        label.setAttribute("data-prop", prop);
        node.append(label);
    }
    node.getBoundingClientRect = () => bounds;
    return node;
}

const DESCRIPTORS = new Map<string, ColumnDescriptor>([
    ["name", { key: "name", label: "Сырьё" } as ColumnDescriptor],
    ["asset", { key: "asset", label: "Актив" } as ColumnDescriptor],
]);

test("collects relative funnel positions, skips the row-number corner and duplicates", () => {
    const grid = document.createElement("div");
    grid.getBoundingClientRect = () => rect(10, 5, 200, 805);
    grid.append(
        cell(null, rect(12, 5, 24, 57)),
        cell("name", rect(12, 57, 24, 157)),
        cell("name", rect(12, 157, 24, 257)),
        cell("asset", rect(36, 157, 24, 257)),
        cell("missing", rect(36, 257, 24, 357)),
    );

    expect(collectFunnelPositions(grid, DESCRIPTORS)).toEqual({
        positions: [
            { prop: "name", label: "Сырьё", left: 152, top: 2, height: 24 },
            { prop: "asset", label: "Актив", left: 252, top: 26, height: 24 },
        ],
        top: 2,
        bottom: 50,
    });
});

test("empty grids report no funnel band", () => {
    const grid = document.createElement("div");
    grid.getBoundingClientRect = () => rect(0, 0, 0, 0);
    expect(collectFunnelPositions(grid, DESCRIPTORS)).toEqual({
        positions: [],
        top: Number.POSITIVE_INFINITY,
        bottom: Number.NEGATIVE_INFINITY,
    });
});

test("funnel identity ignores sub-pixel wobble but not label or prop changes", () => {
    const first: FunnelPosition = { prop: "name", label: "Сырьё", left: 100, top: 2, height: 24 };
    expect(sameFunnelPositions([first], [{ ...first, left: 100.4, top: 2.2, height: 23.6 }])).toBe(
        true,
    );
    expect(sameFunnelPositions([first], [{ ...first, label: "Другое" }])).toBe(false);
    expect(sameFunnelPositions([first], [{ ...first, prop: "asset" }])).toBe(false);
    expect(sameFunnelPositions([], [first])).toBe(false);
});

test("unhide buttons compare the fields that affect layout", () => {
    const button: UnhideButton = {
        key: "1:note",
        props: ["note"],
        entries: [],
        left: 120,
        top: 24,
        label: "Показать скрытые столбцы (1)",
        service: false,
        priority: 2,
    };
    expect(sameUnhideButtons([button], [{ ...button, entries: [] }])).toBe(true);
    expect(sameUnhideButtons([button], [{ ...button, left: 121 }])).toBe(false);
    expect(sameUnhideButtons([button], [{ ...button, priority: 3 }])).toBe(false);
});

test("header height follows row density, adding the gutter only when a label wraps", () => {
    // «Сузить строки» switches rowHeight from 36 to 18. A single-line header
    // must shrink with it; a wrapped label keeps one gutter of 4px per extra
    // line. This is what the group-row corner reads through the cell-scoped
    // `--revo-grid-header-height`.
    expect(headerHeightForLines(1, 36)).toBe(36);
    expect(headerHeightForLines(1, 18)).toBe(18);
    expect(headerHeightForLines(2, 36)).toBe(76);
    expect(headerHeightForLines(2, 18)).toBe(40);
    expect(headerHeightForLines(3, 36)).toBe(112);
    expect(headerHeightForLines(3, 18)).toBe(58);
});

test("grouped-header cells spanning both rows are excluded from wrap measurement", () => {
    const pinned = document.createElement("div");
    pinned.className = "rgHeaderCell report-header-cell--rowspan";
    const leaf = document.createElement("div");
    leaf.className = "rgHeaderCell";
    expect(shouldMeasureHeaderWrap(pinned)).toBe(false);
    expect(shouldMeasureHeaderWrap(leaf)).toBe(true);
});
