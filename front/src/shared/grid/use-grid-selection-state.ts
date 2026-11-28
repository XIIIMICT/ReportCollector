"use client";

/**
 * Shared DataGrid cell-selection state: viewport normalization, the published
 * range, pinned-row guard and programmatic range helpers.
 *
 * Extracted verbatim from `data-grid.tsx`. The state itself stays in the
 * component (`setSelectionRange` is passed in), so every consumer reads the
 * same values and no dependency list changed.
 */
import type { ColumnRegular, RangeArea } from "@revolist/react-datagrid";
import {
    useCallback,
    useMemo,
    useRef,
    type Dispatch,
    type MutableRefObject,
    type SetStateAction,
} from "react";

import type { GridRow } from "./grid-config";
import type { RevoGridAdapter } from "./revo-grid-adapter";

export type GridSelectionStateInput = {
    flatColumns: ColumnRegular[];
    rows: GridRow[];
    gridAdapter: RevoGridAdapter<GridRow>;
    getVisibleRows: () => Promise<GridRow[]>;
    setSelectionRange: Dispatch<SetStateAction<RangeArea | null>>;
    setSelectedRowIds: Dispatch<SetStateAction<string[]>>;
    rowSelectionAnchorRef: MutableRefObject<number | null>;
};

export function useGridSelectionState({
    flatColumns,
    rows,
    gridAdapter,
    getVisibleRows,
    setSelectionRange,
    setSelectedRowIds,
    rowSelectionAnchorRef,
}: GridSelectionStateInput) {
    /**
     * RevoGrid reports focus/range x inside the CLICKED viewport: with
     * `colPinStart` columns, x=0 of the scrolling `rgCol` viewport is the first
     * UNPINNED column. The clipboard, presence and footer status index the full
     * `flatColumns` list (pinned first), so a click on «Объём, т» otherwise
     * selects «Базис поставки» and paste writes to the wrong cell. Normalize the
     * scrolling viewport's coordinates before publishing a range.
     */
    const pinnedColumnCount = useMemo(
        () => flatColumns.filter((column) => column.pin === "colPinStart").length,
        [flatColumns],
    );
    const globalRange = useCallback(
        (range: RangeArea, viewportType?: string): RangeArea =>
            viewportType === "rgCol" && pinnedColumnCount > 0
                ? { ...range, x: range.x + pinnedColumnCount, x1: range.x1 + pinnedColumnCount }
                : range,
        [pinnedColumnCount],
    );

    const selectionRangeRef = useRef<RangeArea | null>(null);
    /**
     * The current focus/range belongs to the pinned-row strip. Its coordinates
     * are indices of `pinnedTopSource`, NOT of the main `rgRow` source — any
     * clipboard or edit action that maps `y` to `visibleRows` must be refused
     * rather than silently touching the wrong row.
     */
    const selectionInPinnedRowRef = useRef(false);
    const updateSelectionRange = useCallback((range: RangeArea | null) => {
        selectionRangeRef.current = range;
        setSelectionRange(range);
    }, []);

    /**
     * Programmatic range selection through the grid's public API.
     * setCellsFocus updates the selection store (focus + range), and refresh
     * forces the overlay redraw: without it the state updates but the frame
     * doesn't appear (Stencil doesn't redraw the overlay on external store
     * changes). Writing directly to overlay-selectionStore doesn't work —
     * there's a raw observable without setRange/setFocus.
     */
    const applyGridRange = useCallback(
        async (start: { x: number; y: number }, end: { x: number; y: number }) => {
            await gridAdapter.setRange(start, end);
        },
        [gridAdapter],
    );

    const clearGridSelection = useCallback(() => {
        // The adapter also clears RevoGrid's private focus-restoration cache.
        void gridAdapter.clearRange();
        updateSelectionRange(null);
    }, [gridAdapter, updateSelectionRange]);

    // Ctrl+A: one contiguous range over all data cells. Headers aren't
    // selected (merged headers' border doesn't match), the «добавить запись»
    // row is outside the range too, row selection is reset — only the cell
    // range remains.
    const selectAllCells = useCallback(async () => {
        if (rows.length === 0 || flatColumns.length === 0) return;
        // Selection coordinates are screen indexes: derive the range from the
        // visible source (sorting/filtering applied), not the original rows.
        const visible = await getVisibleRows();
        let lastDataIndex = visible.length - 1;
        while (lastDataIndex >= 0 && visible[lastDataIndex]?.isPlaceholder) {
            lastDataIndex -= 1;
        }
        if (lastDataIndex < 0) return;
        const start = { x: 0, y: 0 };
        const end = { x: flatColumns.length - 1, y: lastDataIndex };
        await applyGridRange(start, end);
        updateSelectionRange({ x: 0, y: 0, x1: end.x, y1: end.y });
        setSelectedRowIds([]);
        rowSelectionAnchorRef.current = null;
    }, [
        applyGridRange,
        flatColumns.length,
        getVisibleRows,
        rows,
        setSelectedRowIds,
        updateSelectionRange,
    ]);

    return {
        globalRange,
        selectionRangeRef,
        selectionInPinnedRowRef,
        updateSelectionRange,
        applyGridRange,
        clearGridSelection,
        selectAllCells,
    };
}
