"use client";

/**
 * Shared DataGrid global event wiring: native copy/paste, RevoGrid range and
 * focus events, outside pointer, header funnel interception and lease cancel.
 *
 * Extracted verbatim from `data-grid.tsx`. Calling the hook at the same point
 * preserves effect registration order relative to the keyboard shortcuts.
 */
import type { ColumnRegular, RangeArea } from "@revolist/react-datagrid";
import {
    useEffect,
    type Dispatch,
    type MutableRefObject,
    type RefObject,
    type SetStateAction,
} from "react";

import { keepsGridSelection } from "@/shared/grid/grid-selection";
import { isFromTextEditor } from "@/shared/keyboard";

import type { ColumnDescriptor, GridRow } from "./grid-config";
import type { RevoGridAdapter } from "./revo-grid-adapter";

export type GridFilterTarget = {
    column: string;
    label: string;
    anchor: DOMRect;
};

export type GridGlobalEventsInput = {
    gridRef: RefObject<HTMLRevoGridElement | null>;
    gridAdapter: RevoGridAdapter<GridRow>;
    copySelection: () => Promise<void>;
    pasteIntoSelection: (text?: string) => Promise<void>;
    updateSelectionRange: (range: RangeArea | null) => void;
    selectionRangeRef: MutableRefObject<RangeArea | null>;
    globalRange: (range: RangeArea, viewportType?: string) => RangeArea;
    setSelectedRowIds: Dispatch<SetStateAction<string[]>>;
    rowSelectionAnchorRef: MutableRefObject<number | null>;
    measureViewport: () => Promise<void>;
    filteringEnabled: boolean;
    flatColumnsRef: MutableRefObject<ColumnRegular[]>;
    descriptorByKey: Map<string, ColumnDescriptor>;
    setFilterTarget: Dispatch<SetStateAction<GridFilterTarget | null>>;
    activeLeaseRef: MutableRefObject<string | null>;
    onReleaseLease?: ((keys: string[]) => void) | undefined;
    clearGridSelection: () => void;
};

export function useGridGlobalEvents({
    gridRef,
    gridAdapter,
    copySelection,
    pasteIntoSelection,
    updateSelectionRange,
    selectionRangeRef,
    globalRange,
    setSelectedRowIds,
    rowSelectionAnchorRef,
    measureViewport,
    filteringEnabled,
    flatColumnsRef,
    descriptorByKey,
    setFilterTarget,
    activeLeaseRef,
    onReleaseLease,
    clearGridSelection,
}: GridGlobalEventsInput) {
    useEffect(() => {
        const grid = gridRef.current;
        if (!grid) return;
        const handleCopy = (event: ClipboardEvent) => {
            if (!gridAdapter.isTarget(event)) return;
            const active = document.activeElement as HTMLElement | null;
            if (
                active &&
                (active.tagName === "INPUT" ||
                    active.tagName === "TEXTAREA" ||
                    active.isContentEditable)
            ) {
                const selection = window.getSelection()?.toString() ?? "";
                event.clipboardData?.setData("text/plain", selection);
                event.preventDefault();
                event.stopPropagation();
                return;
            }
            // Range copying goes through the same async path as Ctrl+C (the
            // current visible source is needed: sorting/filtering change the
            // index mapping).
            event.preventDefault();
            event.stopPropagation();
            void copySelection();
        };
        const handleSetRange = (event: Event) => {
            const detail = (event as CustomEvent<RangeArea & { type?: string }>).detail;
            updateSelectionRange(globalRange(detail, detail.type));
        };
        const handleFocusCell = (event: Event) => {
            const detail = (
                event as CustomEvent<{
                    focus: { x: number; y: number };
                    end: { x: number; y: number };
                    range?: RangeArea;
                    colType?: string;
                }>
            ).detail;
            if (!detail) return;
            updateSelectionRange(
                globalRange(
                    detail.range ?? {
                        x: detail.focus.x,
                        y: detail.focus.y,
                        x1: detail.end.x,
                        y1: detail.end.y,
                    },
                    detail.colType,
                ),
            );
            setSelectedRowIds([]);
            rowSelectionAnchorRef.current = null;
        };
        const handlePaste = (event: ClipboardEvent) => {
            if (isFromTextEditor(event)) return;
            const grid = gridRef.current;
            if (!grid) return;
            // The paste belongs to this grid when it happens inside it, or
            // when the grid has an active selection: selecting a cell can
            // leave the focus on body (focuscell → re-render → blur), and a
            // plain isGridTarget check on the event target would lose it.
            if (!gridAdapter.isTarget(event) && selectionRangeRef.current === null) return;
            const text = event.clipboardData?.getData("text/plain");
            if (text == null || text === "") return;
            event.preventDefault();
            event.stopPropagation();
            void pasteIntoSelection(text);
        };
        const handleAfterFilterApply = () => {
            void measureViewport();
        };
        /**
         * The header funnel opens OUR popover.
         *
         * RevoGrid's `.rv-filter` button is the click target (it is what renders
         * something the user can see), but its own handler opens RevoGrid's
         * condition panel — and a header click also starts a sort. Both run
         * after a `click` that bubbles through the grid, so the interception is
         * registered on `document` in the CAPTURE phase: the right target is
         * still known, yet RevoGrid never sees the event it would react to.
         *
         * `document`, not the grid element: React's own listeners live on the
         * container above it, so a capture listener on the grid would still run
         * after the click had already reached RevoGrid's handlers.
         */
        const handleFilterClickCapture = (event: Event) => {
            const target = event.target as Element | null;
            // The funnel is ours (drawn by the column template); RevoGrid's own
            // `.rv-filter` is hidden inside the shadow root.
            const funnel = target?.closest?.(".header-filter-button") ?? null;
            if (!funnel || !filteringEnabled) return;
            if (!gridRef.current?.contains(funnel)) return;
            const cell = funnel.closest(".rgHeaderCell") as HTMLElement | null;
            if (!cell) return;
            // RevoGrid's header cell carries only `data-col`, and that is the
            // VIEWPORT's position (the leaf's index among the rendered
            // columns), not the column's own order — reading `flatColumns`
            // with it is right only while the grid is not grouped. Prefer the
            // prop the column template stamps into `.header-content`, and fall
            // back to the index.
            const propFromHeader =
                funnel.getAttribute("data-prop") ??
                cell.querySelector("[data-prop]")?.getAttribute("data-prop");
            const index = Number(cell.getAttribute("data-col"));
            const indexed = Number.isFinite(index) ? flatColumnsRef.current[index] : undefined;
            const prop = propFromHeader ?? (indexed ? String(indexed.prop) : null);
            if (!prop || !descriptorByKey.has(prop)) return;
            event.preventDefault();
            event.stopPropagation();
            setFilterTarget({
                column: prop,
                label: descriptorByKey.get(prop)?.label ?? prop,
                anchor: cell.getBoundingClientRect(),
            });
        };
        // A header click on RevoGrid's native filter funnel also falls through to
        // the column sort (`beforeheaderclick`), so opening a filter silently
        // sorts the column as well. Suppress the sort for funnel clicks.
        const handleBeforeHeaderClickCapture = (event: Event) => {
            const originalEvent = (event as CustomEvent<{ originalEvent?: MouseEvent | null }>)
                .detail?.originalEvent;
            const target = originalEvent?.target as Element | null;
            if (!target) return;
            const hit = target.classList?.contains("rv-filter") || target.closest?.(".rv-filter");
            if (hit) event.preventDefault();
        };
        const handleCancelEdit = () => {
            if (!activeLeaseRef.current) return;
            onReleaseLease?.([activeLeaseRef.current]);
            activeLeaseRef.current = null;
        };
        /**
         * A click anywhere OUTSIDE the grid drops the selection.
         *
         * revo-grid clears its own focus rectangle when the pointer leaves for
         * the page (that is why `Del` stopped working), but it emits no event
         * for it — so without this the footer status and the collaboration
         * presence kept advertising a selection that no longer existed.
         *
         * Capture phase, so it runs before the click's own handlers. A click
         * INSIDE the grid is ignored, and so is a click on one of the grid's
         * PORTALS — the cell editor, a header-filter popover, the smart select —
         * which React renders into `document.body`, outside the shell; treating
         * those as outside would clear the very range being edited. The table
         * action bar is exempt for the same reason (`keepsGridSelection`): its
         * row buttons read the selection they would otherwise erase mid-press.
         */
        const handleOutsidePointerDown = (event: PointerEvent) => {
            const target = event.target;
            if (!(target instanceof Element)) return;
            if (keepsGridSelection(target)) return;
            const shell = grid.closest(".revo-grid-shell") ?? grid;
            if (shell.contains(target)) return;
            clearGridSelection();
            setSelectedRowIds([]);
            rowSelectionAnchorRef.current = null;
        };
        window.addEventListener("copy", handleCopy, true);
        window.addEventListener("paste", handlePaste, true);
        document.addEventListener("pointerdown", handleOutsidePointerDown, true);
        const removeSetRange = gridAdapter.on("setRange", handleSetRange);
        const removeFocusCell = gridAdapter.on("focusCell", handleFocusCell);
        const removeAfterFilterApply = gridAdapter.on("afterFilterApply", handleAfterFilterApply);
        const removeCancelEdit = gridAdapter.on("cancelEdit", handleCancelEdit);
        const removeBeforeHeaderClick = gridAdapter.on(
            "beforeHeaderClick",
            handleBeforeHeaderClickCapture,
            true,
        );
        document.addEventListener("click", handleFilterClickCapture, true);
        return () => {
            window.removeEventListener("copy", handleCopy, true);
            window.removeEventListener("paste", handlePaste, true);
            removeSetRange();
            removeFocusCell();
            removeAfterFilterApply();
            removeCancelEdit();
            removeBeforeHeaderClick();
            document.removeEventListener("click", handleFilterClickCapture, true);
            document.removeEventListener("pointerdown", handleOutsidePointerDown, true);
        };
    }, [
        clearGridSelection,
        copySelection,
        descriptorByKey,
        filteringEnabled,
        globalRange,
        gridAdapter,
        onReleaseLease,
        pasteIntoSelection,
        updateSelectionRange,
        measureViewport,
    ]);
}
