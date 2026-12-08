"use client";

/**
 * Directional completion of a cell edit: suppress RevoGrid's hardcoded
 * downward move and move the selection to the right instead.
 *
 * RevoGrid commits an edit from `beforecellsave` and then calls `focusNext()`,
 * which synthesizes ARROW_DOWN. That event is not cancellable here (the save
 * detail is a CustomEvent, not a GridEvent), so set `detail.preventFocus` on
 * the save detail instead: `onEditCell` checks it before calling `focusNext`.
 *
 * The saved event is emitted by the inner overlay-selection component and
 * bubbles/composes to the RevoGrid host, but it is not typed as a host prop in
 * this RevoGrid version — listen on the host with `addEventListener`.
 *
 * Two kinds of commit are handled:
 *  - Enter while a cell is selected: the next save advances right (or stays on
 *    the last row) according to `shouldMoveRight`.
 *  - A mouse pick in a SmartSelect/reference editor: there is no Enter keydown
 *    to mark the save, but the user still expects the selection to advance.
 *    For these commits we advance right only when `shouldMoveRightForPick` says
 *    so (horizontal fill mode or an add-new/last row); ordinary vertical picks
 *    keep RevoGrid's default downward move.
 *
 * The direction is decided at save time from fresh fillDirection/row data, so
 * toggling the fill mode takes effect immediately.
 */
import type { RangeArea } from "@revolist/react-datagrid";
import { useEffect, useRef, type MutableRefObject, type RefObject } from "react";

import type { RevoGridAdapter } from "./revo-grid-adapter";

export type GridEnterNavigationInput<TRow> = {
    gridRef: RefObject<HTMLRevoGridElement | null>;
    /** Only the scope check is needed — keep the type independent of the row type. */
    gridAdapter: Pick<RevoGridAdapter, "isTarget">;
    selectionRangeRef: MutableRefObject<RangeArea | null>;
    applyGridRange: (
        start: { x: number; y: number },
        end: { x: number; y: number },
    ) => Promise<void>;
    updateSelectionRange: (range: RangeArea | null) => void;
    getVisibleRows: () => Promise<TRow[]>;
    /** True for every save that must advance right rather than down. */
    shouldMoveRight: (row: TRow | undefined, rowIndex: number) => boolean;
    /**
     * Synchronous check for a mouse-picked editor commit: RevoGrid reads
     * `preventFocus` immediately after `beforecellsave`, so there is no time to
     * await row data. Callers decide from their own current fillDirection/rows.
     * When omitted, mouse picks keep RevoGrid's native downward move.
     */
    shouldMoveRightForPick?: ((rowIndex: number) => boolean) | undefined;
    /** RevoGrid reports viewport x; convert to the full column index. */
    globalRange: (range: RangeArea, viewportType?: string) => RangeArea;
    /** Every column, including the pinned ones. */
    columnCount: number;
    /**
     * Open the target cell's own editor after a suppressed rightward move.
     * Without this, suppressing `focusNext()` leaves RevoGrid's built-in text
     * editor mounted on the new cell, so a dictionary cell shows a stale text
     * input instead of its SmartSelect. Called once the range has advanced.
     */
    openTargetEditor?: (cell: { x: number; y: number }) => void;
    /**
     * A computed field can never receive input. When the cell the move would
     * land on is computed, the hook advances one more step in the SAME
     * direction (right in horizontal fill, down in vertical fill) past every
     * computed cell. Coordinates are FULL grid indices, after `globalRange`.
     */
    isCalculatedCell?: (cell: { x: number; y: number }) => boolean;
    /** Use when the grid keeps only a sparse loaded set of rows. */
    getSourceRows?: () => Promise<TRow[]>;
};

export function useGridEnterNavigation<TRow>({
    gridRef,
    gridAdapter,
    selectionRangeRef,
    applyGridRange,
    updateSelectionRange,
    getVisibleRows,
    shouldMoveRight,
    shouldMoveRightForPick,
    globalRange,
    columnCount,
    openTargetEditor,
    isCalculatedCell,
    getSourceRows,
}: GridEnterNavigationInput<TRow>) {
    const enterMarkRef = useRef(false);
    const inputRef = useRef({
        selectionRangeRef,
        applyGridRange,
        updateSelectionRange,
        getVisibleRows,
        shouldMoveRight,
        shouldMoveRightForPick,
        globalRange,
        columnCount,
        openTargetEditor,
        isCalculatedCell,
        getSourceRows,
    });
    inputRef.current = {
        selectionRangeRef,
        applyGridRange,
        updateSelectionRange,
        getVisibleRows,
        shouldMoveRight,
        shouldMoveRightForPick,
        globalRange,
        columnCount,
        openTargetEditor,
        isCalculatedCell,
        getSourceRows,
    };

    useEffect(() => {
        const markEnter = (event: KeyboardEvent) => {
            if (event.key !== "Enter" || event.repeat || event.defaultPrevented) return;
            if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
            const grid = gridRef.current;
            // An Enter that commits a cell edit comes either from the selected
            // cell or from the editor input itself (RevoGrid's TextEditor and
            // the React editors both save on the input's Enter). Both are
            // inside the grid, so `isTarget` is the only scope check needed.
            if (!grid || !gridAdapter.isTarget(event)) return;
            if (inputRef.current.selectionRangeRef.current === null) return;
            enterMarkRef.current = true;
            window.setTimeout(() => {
                enterMarkRef.current = false;
            }, 0);
        };

        const captureBeforeSave = (event: Event) => {
            const detail = (event as CustomEvent<Record<string, unknown>>).detail;
            if (!detail || typeof detail !== "object") return;
            const fromEnter = enterMarkRef.current;
            enterMarkRef.current = false;
            const input = inputRef.current;
            const rowIndex = Number(detail.rgRow ?? 0);
            // RevoGrid reads `preventFocus` from the SAME detail object after
            // emitting `beforecellsave`, so the decision to take over the move
            // must be synchronous. Suppressing the native move without moving
            // leaves the editor open — focusNext() is what closes it — so every
            // take-over path below either applies a range or replays ARROW_DOWN.
            // A Tab commit already carries preventFocus and must stay untouched.
            if (detail.preventFocus === true) return;
            const pickedRight = input.shouldMoveRightForPick?.(rowIndex);
            const moveRight = pickedRight ?? fromEnter;
            // Enter and a mouse pick are both data entry, so both take over:
            // a vertical fill must skip computed cells too, and RevoGrid's
            // native focusNext() cannot do that. Saves with neither (blur
            // autosave, programmatic commits) keep the native behaviour.
            if (!moveRight && !fromEnter && input.shouldMoveRightForPick === undefined) return;
            detail.preventFocus = true;

            // If we suppressed the native move but cannot actually advance,
            // restore it by replaying RevoGrid's own ARROW_DOWN path. Without
            // this the editor would stay mounted: focusNext() is what closes an
            // editor after a plain text cell save.
            const restoreNativeMove = () => {
                const grid = gridRef.current;
                if (!grid) return;
                grid.dispatchEvent(
                    new KeyboardEvent("keydown", {
                        key: "ArrowDown",
                        code: "ArrowDown",
                        bubbles: true,
                        composed: true,
                    }),
                );
            };

            const viewportRange: RangeArea = {
                x: Number(detail.rgCol ?? 0),
                y: rowIndex,
                x1: Number(detail.rgCol ?? 0),
                y1: rowIndex,
            };
            void (async () => {
                // `beforecellsave.type` is the ROW dimension, not the column
                // dimension, so it cannot tell us whether rgCol is a pinned
                // viewport index. Ask the grid for the focused cell: its
                // colType is `colPinStart` for pinned columns and `rgCol`
                // otherwise — exactly what `globalRange` expects.
                const focused = await gridRef.current?.getFocused();
                const range = input.globalRange(viewportRange, focused?.colType);
                const rows = await input.getVisibleRows();
                const index = range.y;
                const row = rows[index];
                const loaded =
                    row === undefined && input.getSourceRows
                        ? (await input.getSourceRows()).find(
                              (candidate) => (candidate as { __id?: string }).__id === undefined,
                          )
                        : row;
                // Horizontal fill advances right; vertical fill advances down.
                // On the tail row vertical mode still uses the existing
                // rightward fallback (`shouldMoveRight` is true there).
                const canMoveRight = input.shouldMoveRight(loaded ?? row, index);
                let direction: "right" | "down" =
                    moveRight || (index >= rows.length - 1 && canMoveRight) ? "right" : "down";
                if (direction === "right" && !canMoveRight) {
                    restoreNativeMove();
                    return;
                }
                const step = direction === "right" ? { x: 1, y: 0 } : { x: 0, y: 1 };
                let next =
                    direction === "right"
                        ? { x: range.x + 1, y: range.y }
                        : { x: range.x, y: range.y + 1 };
                const inBounds = (cell: { x: number; y: number }) =>
                    cell.x >= 0 &&
                    cell.x < input.columnCount &&
                    cell.y >= 0 &&
                    cell.y < rows.length;
                // Computed fields never receive input: keep stepping in the
                // same direction until the target is an ordinary cell.
                while (inBounds(next) && input.isCalculatedCell?.(next) === true) {
                    next = { x: next.x + step.x, y: next.y + step.y };
                }
                if (!inBounds(next)) {
                    restoreNativeMove();
                    return;
                }
                await input.applyGridRange(next, next);
                input.updateSelectionRange({ x: next.x, y: next.y, x1: next.x, y1: next.y });

                // `preventFocus` stops RevoGrid from closing the source editor.
                // Replay its own Escape cancel path on the overlay: that clears
                // the editor's `currentEditor` so it does not render the old
                // cell's text on the target cell when the next editor opens.
                const overlay = gridRef.current?.querySelector("revogr-overlay-selection");
                if (overlay) {
                    const EventCtor =
                        overlay.ownerDocument.defaultView?.KeyboardEvent ?? KeyboardEvent;
                    overlay.dispatchEvent(
                        new EventCtor("keydown", {
                            key: "Escape",
                            code: "Escape",
                            bubbles: true,
                            composed: true,
                        }),
                    );
                }
                // Native vertical focusNext() only moves the selection and
                // closes the editor; it never opens the next cell's editor.
                // The horizontal handoff DOES open it (dictionary pickers).
                if (direction === "right") input.openTargetEditor?.(next);
            })();
        };

        document.addEventListener("keydown", markEnter, true);
        const grid = gridRef.current;
        grid?.addEventListener("beforecellsave", captureBeforeSave, true);
        return () => {
            document.removeEventListener("keydown", markEnter, true);
            grid?.removeEventListener("beforecellsave", captureBeforeSave, true);
        };
    }, [gridAdapter, gridRef]);
}
