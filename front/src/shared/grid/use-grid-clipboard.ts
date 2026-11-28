"use client";

/**
 * Shared DataGrid clipboard lifecycle: copy, cut and paste.
 *
 * Extracted verbatim from `data-grid.tsx` so the event wiring (keyboard, native
 * clipboard events, action bar) keeps calling the same stable callbacks. Every
 * value that used to be captured from the component is now an explicit input;
 * the dependency lists are unchanged.
 */
import type { ColumnRegular, RangeArea } from "@revolist/react-datagrid";
import { useCallback, type MutableRefObject, type RefObject } from "react";

import {
    copyToClipboard,
    parsePastedText,
    pasteTargetRange,
    readFromClipboard,
    rowsForSelectedIds,
    serializeCellValue,
} from "./grid-clipboard";
import type { ColumnDescriptor, GridRow } from "./grid-config";
import type { GridCoordinate, RevoGridAdapter } from "./revo-grid-adapter";

export type GridClipboardInput = {
    gridRef: RefObject<HTMLRevoGridElement | null>;
    gridAdapter: RevoGridAdapter<GridRow>;
    /** Only `length` is read: the raw (possibly grouped) column list. */
    columns: readonly unknown[];
    flatColumns: ColumnRegular[];
    rows: GridRow[];
    selectedRowIds: string[];
    descriptorByKey: Map<string, ColumnDescriptor>;
    editableKeys: Set<string>;
    selectionRangeRef: MutableRefObject<RangeArea | null>;
    selectionInPinnedRowRef: MutableRefObject<boolean>;
    getVisibleRows: () => Promise<GridRow[]>;
    applyGridRange: (start: GridCoordinate, end: GridCoordinate) => Promise<void>;
    updateSelectionRange: (range: RangeArea | null) => void;
    onPasteTruncated?: (() => void) | undefined;
};

export function useGridClipboard({
    gridRef,
    gridAdapter,
    columns,
    flatColumns,
    rows,
    selectedRowIds,
    descriptorByKey,
    editableKeys,
    selectionRangeRef,
    selectionInPinnedRowRef,
    getVisibleRows,
    applyGridRange,
    updateSelectionRange,
    onPasteTruncated,
}: GridClipboardInput) {
    const buildCopyText = useCallback(
        async (range: RangeArea | null): Promise<string | null> => {
            if (columns.length === 0) return null;
            // A range in the pinned strip is not a range of the main source.
            if (selectionInPinnedRowRef.current && selectedRowIds.length === 0) return null;
            const allProps = flatColumns.map((column) => column.prop);
            const lines: string[] = [];
            if (selectedRowIds.length > 0) {
                // One keyed pass instead of `rows.find` per selected id: a large
                // row-header selection used to cost O(selected × rows).
                for (const row of rowsForSelectedIds(rows, selectedRowIds)) {
                    lines.push(allProps.map((prop) => serializeCellValue(row[prop])).join("\t"));
                }
            } else {
                const visible = await getVisibleRows();
                const target = range ?? {
                    x: 0,
                    y: 0,
                    x1: flatColumns.length - 1,
                    y1: visible.length - 1,
                };
                if (target.x1 < target.x || target.y1 < target.y) return null;
                const props = flatColumns
                    .slice(target.x, target.x1 + 1)
                    .map((column) => column.prop);
                for (let y = target.y; y <= Math.min(target.y1, visible.length - 1); y++) {
                    const row = visible[y];
                    if (!row) continue;
                    lines.push(props.map((prop) => serializeCellValue(row[prop])).join("\t"));
                }
            }
            const text = lines.join("\n");
            return text || null;
        },
        [columns, flatColumns, getVisibleRows, rows, selectedRowIds],
    );

    const copySelection = useCallback(async () => {
        const text = await buildCopyText(selectionRangeRef.current);
        if (text === null) return;
        await copyToClipboard(text);
    }, [buildCopyText]);

    const cutSelection = useCallback(async () => {
        const grid = gridRef.current;
        if (!grid) return;
        const range = selectionRangeRef.current;
        if (!range) return;
        const text = await buildCopyText(range);
        if (text === null) return;
        // A failed write aborts the cut: source cells stay as they were.
        if (!(await copyToClipboard(text))) return;
        // Models come from the current visible source: under sorting/filtering
        // the displayed row index doesn't match the original rows index.
        const visible = await getVisibleRows();
        const data: Record<string, Record<string, unknown>> = {};
        const models: GridRow[] = [];
        for (let y = range.y; y <= Math.min(range.y1, visible.length - 1); y++) {
            const row = visible[y];
            if (!row) continue;
            models[y] = row;
            const patch: Record<string, unknown> = {};
            for (let x = range.x; x <= range.x1; x++) {
                const column = flatColumns[x] as ColumnRegular | undefined;
                if (!column) continue;
                const descriptor = descriptorByKey.get(String(column.prop));
                if (!descriptor || !editableKeys.has(descriptor.key)) continue;
                // Boolean fields have no "empty" state — cutting skips them.
                if (descriptor.kind === "boolean") continue;
                patch[String(column.prop)] = descriptor.kind === "assetsMulti" ? [] : "";
            }
            if (Object.keys(patch).length > 0) data[String(y)] = patch;
        }
        if (Object.keys(data).length === 0) return;
        // Go through rangeeditapply: beforeRangeEdit itself skips busy and
        // locked cells (the values are already in the clipboard by then).
        gridAdapter.dispatchRangeEdit({
            data,
            models,
            type: "rgRow",
            oldRange: range,
            newRange: range,
        });
        // Select the cut range (rangeeditapply doesn't move the selection itself).
        void applyGridRange({ x: range.x, y: range.y }, { x: range.x1, y: range.y1 });
    }, [
        applyGridRange,
        buildCopyText,
        descriptorByKey,
        editableKeys,
        flatColumns,
        getVisibleRows,
        gridAdapter,
    ]);

    const pasteIntoSelection = useCallback(
        async (text?: string) => {
            const grid = gridRef.current;
            if (!grid) return;
            if (text == null) {
                text = (await readFromClipboard()) ?? undefined;
            }
            if (!text) return;
            // Excel leaves a trailing line break (and trailing tabs) in the
            // buffer — the parser trims them, otherwise an extra empty cell
            // below overwrites a neighbor nobody asked for (landmine 4).
            const parsed = parsePastedText(text);
            if (parsed.length === 0) return;
            const range = selectionRangeRef.current;
            if (!range) return;
            // Coordinates in the pinned strip index `pinnedTopSource` — pasting
            // there would land on unrelated main rows.
            if (selectionInPinnedRowRef.current) return;

            const pasteHeight = parsed.length;
            const pasteWidth = Math.max(0, ...parsed.map((row) => row.length));
            // Models come from the current visible source: under sorting/filtering
            // the displayed row index doesn't match the original rows index.
            const visibleRows = await getVisibleRows();
            const visible = visibleRows.filter((row): row is GridRow => row !== undefined);
            // One cell — paste the whole buffer starting from it. Two or more —
            // paste only into the selection: a bigger buffer is trimmed by it
            // (Toast), a smaller one is pasted as-is, other cells untouched.
            const { range: target, truncated } = pasteTargetRange(
                range,
                { height: pasteHeight, width: pasteWidth },
                { rows: visible.length, columns: flatColumns.length },
            );
            if (truncated) onPasteTruncated?.();

            const data: Record<string, Record<string, unknown>> = {};
            const models: GridRow[] = [];
            for (let y = target.y; y <= target.y1; y++) {
                const row = visible[y];
                if (!row) continue;
                models[y] = row;
                const patch: Record<string, unknown> = {};
                for (let x = target.x; x <= target.x1; x++) {
                    const column = flatColumns[x] as ColumnRegular | undefined;
                    if (!column) continue;
                    const sourceCol = parsed[y - target.y]?.[x - target.x];
                    if (sourceCol === undefined) continue;
                    patch[String(column.prop)] = sourceCol;
                }
                if (Object.keys(patch).length > 0) data[String(y)] = patch;
            }
            gridAdapter.dispatchRangeEdit({
                data,
                models,
                type: "rgRow",
                oldRange: range,
                newRange: target,
            });
            // After the paste, select exactly the pasted cells. The grid's own
            // `setrange` event does not fire on the programmatic path, so the
            // published range (footer status + presence) is updated here.
            await applyGridRange({ x: target.x, y: target.y }, { x: target.x1, y: target.y1 });
            updateSelectionRange(target);
        },
        [
            applyGridRange,
            flatColumns,
            getVisibleRows,
            gridAdapter,
            onPasteTruncated,
            updateSelectionRange,
        ],
    );

    return { buildCopyText, copySelection, cutSelection, pasteIntoSelection };
}
