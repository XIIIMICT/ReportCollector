"use client";

/**
 * Shared DataGrid sorting helpers: imperative plugin push, restored sorting on
 * mount, priority markers and the active-sorting notification.
 *
 * Extracted verbatim from `data-grid.tsx`; refs and the section stay in the
 * component, and effect dependencies are unchanged.
 */
import { useCallback, useEffect, type MutableRefObject } from "react";

import type { SectionId } from "./grid-config";
import { placeholderLastCellCompare } from "./grid-format";

export type GridSortingOrder = "asc" | "desc";

export type GridSortingConfig = {
    columns: Array<{
        prop: string;
        order: GridSortingOrder;
        cellCompare: typeof placeholderLastCellCompare;
    }>;
};

export type GridSortingInput = {
    gridRef: MutableRefObject<HTMLRevoGridElement | null>;
    sortingBySectionRef: MutableRefObject<Map<SectionId, GridSortingConfig>>;
    section: SectionId;
    sortingVersion: number;
    onSortingChange?: ((active: boolean) => void) | undefined;
    /** Comparator for reference columns whose visible label lives elsewhere. */
    sortCellCompare?: typeof placeholderLastCellCompare | undefined;
};

export function useGridSorting({
    gridRef,
    sortingBySectionRef,
    section,
    sortingVersion,
    onSortingChange,
    sortCellCompare = placeholderLastCellCompare,
}: GridSortingInput) {
    const pushSortingToPlugin = useCallback(
        (columns: GridSortingConfig["columns"] | undefined) => {
            const grid = gridRef.current;
            if (!grid) return;
            // The column list IS the priority: the plugin derives its
            // `sortingOrder` from it, and that order decides which column wins.
            grid.sorting = {
                columns: (columns ?? []).map((column) => ({
                    prop: column.prop,
                    order: column.order,
                    cellCompare: sortCellCompare,
                })),
            };
        },
        [sortCellCompare],
    );

    // A remembered sorting exists before the grid mounts, so nothing would ever
    // hand it over: pushed once, right after mount, in the stored order.
    useEffect(() => {
        pushSortingToPlugin(sortingBySectionRef.current.get(section)?.columns);
        // oxlint-disable-next-line react-hooks/exhaustive-deps
    }, [section, pushSortingToPlugin]);

    const sortingActive = (sortingBySectionRef.current.get(section)?.columns.length ?? 0) > 0;
    const syncSortPriorityMarkers = useCallback(() => {
        const grid = gridRef.current;
        if (!grid) return;
        const columns = sortingBySectionRef.current.get(section)?.columns ?? [];
        const priorities = new Map(
            columns.map((column, index) => [String(column.prop), index + 1]),
        );
        for (const cell of grid.querySelectorAll<HTMLElement>(".rgHeaderCell")) {
            const prop = cell.querySelector("[data-prop]")?.getAttribute("data-prop");
            const indicator = cell.querySelector<HTMLElement>(".sort-indicator");
            if (!indicator) continue;
            const priority = prop === null || prop === undefined ? undefined : priorities.get(prop);
            if (priority === undefined) {
                if (indicator.hasAttribute("data-sort-priority")) {
                    indicator.removeAttribute("data-sort-priority");
                }
            } else {
                const value = String(priority);
                if (indicator.getAttribute("data-sort-priority") !== value) {
                    indicator.setAttribute("data-sort-priority", value);
                }
            }
        }
    }, [section]);
    useEffect(() => {
        const grid = gridRef.current;
        if (!grid) return;
        syncSortPriorityMarkers();
        // RevoGrid rebuilds the header cells on every sorting/columns change and
        // renders NO rank for a single sort, so the markers are re-applied
        // whenever a header node lands. The observer sits on the whole grid (the
        // header mount is asynchronous), but the callback ignores the batches that
        // only touch DATA rows — a 94k-row form scrolls constantly and must not
        // pay for a header scan on every virtual re-render.
        const touchesHeader = (records: MutationRecord[]) =>
            records.some((record) => {
                const target = record.target as Element | null;
                if (target?.closest?.("revogr-header")) return true;
                // The header element itself being mounted (it is created lazily).
                return [...record.addedNodes].some(
                    (node) => node.nodeType === 1 && (node as Element).tagName === "REVOGR-HEADER",
                );
            });
        const observer = new MutationObserver((records) => {
            if (touchesHeader(records)) syncSortPriorityMarkers();
        });
        observer.observe(grid, { childList: true, subtree: true });
        return () => observer.disconnect();
    }, [sortingVersion, syncSortPriorityMarkers]);
    useEffect(() => {
        onSortingChange?.(sortingActive);
    }, [onSortingChange, sortingActive]);

    return { pushSortingToPlugin, sortingActive };
}
