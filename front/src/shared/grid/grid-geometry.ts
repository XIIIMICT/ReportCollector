/**
 * Pure geometry helpers for the shared DataGrid overlays.
 *
 * These functions only read DOM rects and descriptor maps. They never write to
 * React state or to styles, so the measurement callbacks in `data-grid.tsx`
 * keep owning all side effects and their dependency lists stay unchanged.
 */

import type { HiddenColumnEntry } from "@/shared/grid/hidden-columns-list";

import type { ColumnDescriptor } from "./grid-config";

export type FunnelPosition = {
    prop: string;
    label: string;
    left: number;
    top: number;
    height: number;
};

export type UnhideButton = {
    key: string;
    props: string[];
    entries: HiddenColumnEntry[];
    left: number;
    top: number;
    label: string;
    service: boolean;
    priority: number;
};

/**
 * Header-band height for a given row density and measured label wrap.
 *
 * RevoGrid derives the cell-scoped `--revo-grid-header-height` from
 * `--rg-theme-header-height`, which must be a whole number of data-row heights
 * plus the 4px gutter used by wrapped labels. Keeping this as a pure helper
 * makes the «Сузить строки» contract testable without mounting the grid.
 */
export function headerHeightForLines(lines: number, rowHeight: number): number {
    return lines <= 1 ? rowHeight : lines * rowHeight + 4;
}

/**
 * A grouped-header column without a `path` spans both header rows
 * (`.report-header-cell--rowspan`). Its text is already given two rows of room,
 * so its own wrapping must not grow the header band — and because such cells
 * live in the pinned/left area, counting them made the height jump whenever the
 * viewport scrolled past them. Only measure wrap in ordinary (leaf) cells.
 */
export function shouldMeasureHeaderWrap(cell: HTMLElement): boolean {
    return !cell.classList.contains("report-header-cell--rowspan");
}

/**
 * Read the live header cells into funnel-overlay positions, relative to the
 * grid. The row-number corner has no `data-prop` and is skipped.
 */
export function collectFunnelPositions(
    grid: HTMLElement,
    descriptorByKey: Map<string, ColumnDescriptor>,
): { positions: FunnelPosition[]; top: number; bottom: number } {
    const gridRect = grid.getBoundingClientRect();
    const cells = Array.from(grid.querySelectorAll(".rgHeaderCell")).filter(
        (cell): cell is HTMLElement => cell instanceof HTMLElement,
    );
    let top = Number.POSITIVE_INFINITY;
    let bottom = Number.NEGATIVE_INFINITY;
    const positions: FunnelPosition[] = [];
    const seen = new Set<string>();
    for (const cell of cells) {
        const prop = cell.querySelector("[data-prop]")?.getAttribute("data-prop") ?? null;
        if (!prop || !descriptorByKey.has(prop) || seen.has(prop)) continue;
        seen.add(prop);
        const rect = cell.getBoundingClientRect();
        top = Math.min(top, rect.top - gridRect.top);
        bottom = Math.max(bottom, rect.bottom - gridRect.top);
        positions.push({
            prop,
            label: descriptorByKey.get(prop)?.label ?? prop,
            left: rect.right - gridRect.left,
            top: rect.top - gridRect.top,
            height: rect.height,
        });
    }
    return { positions, top, bottom };
}

/**
 * Raw rects wobble by less than a pixel between frames; identical geometry must
 * keep the previous array identity or the overlay re-renders in a loop.
 */
export function sameFunnelPositions(
    previous: readonly FunnelPosition[],
    next: readonly FunnelPosition[],
): boolean {
    return (
        previous.length === next.length &&
        previous.every((entry, index) => {
            const candidate = next[index];
            if (!candidate) return false;
            return (
                entry.prop === candidate.prop &&
                entry.label === candidate.label &&
                Math.abs(entry.left - candidate.left) < 1 &&
                Math.abs(entry.top - candidate.top) < 1 &&
                Math.abs(entry.height - candidate.height) < 1
            );
        })
    );
}

/** Same identity guard for the hidden-column reveal buttons. */
export function sameUnhideButtons(
    previous: readonly UnhideButton[],
    next: readonly UnhideButton[],
): boolean {
    return (
        previous.length === next.length &&
        previous.every((entry, index) => {
            const candidate = next[index];
            return (
                candidate !== undefined &&
                entry.key === candidate.key &&
                entry.left === candidate.left &&
                entry.top === candidate.top &&
                entry.label === candidate.label &&
                entry.service === candidate.service &&
                entry.priority === candidate.priority
            );
        })
    );
}
