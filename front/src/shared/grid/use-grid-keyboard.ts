"use client";

/**
 * Shared DataGrid keyboard shortcuts: Escape, Ctrl+A/C/X (any keyboard layout).
 *
 * Extracted verbatim from `data-grid.tsx`. The capture-phase listener, its
 * guards and the dependency list are unchanged; Ctrl+V is intentionally left
 * to the native paste event registered by the global clipboard wiring.
 */
import type { RangeArea } from "@revolist/react-datagrid";
import {
    useEffect,
    type Dispatch,
    type MutableRefObject,
    type RefObject,
    type SetStateAction,
} from "react";

import { isFromTextEditor } from "@/shared/keyboard";
import { hasOpenKeyboardOverlay } from "@/shared/ui/modal-presence";
import { hasOpenSmartSelect } from "@/shared/ui/smart-select";

import type { GridRow, SectionId } from "./grid-config";
import type { RevoGridAdapter } from "./revo-grid-adapter";
import { isChunkedSection } from "./section-policy";

export type GridKeyboardInput = {
    gridRef: RefObject<HTMLRevoGridElement | null>;
    gridAdapter: RevoGridAdapter<GridRow>;
    selectionRangeRef: MutableRefObject<RangeArea | null>;
    selectedRowIds: string[];
    clearGridSelection: () => void;
    setSelectedRowIds: Dispatch<SetStateAction<string[]>>;
    rowSelectionAnchorRef: MutableRefObject<number | null>;
    copySelection: () => Promise<void>;
    cutSelection: () => Promise<void>;
    selectAllCells: () => Promise<void>;
    section: SectionId;
};

export function useGridKeyboard({
    gridRef,
    gridAdapter,
    selectionRangeRef,
    selectedRowIds,
    clearGridSelection,
    setSelectedRowIds,
    rowSelectionAnchorRef,
    copySelection,
    cutSelection,
    selectAllCells,
    section,
}: GridKeyboardInput) {
    useEffect(() => {
        const isEditableTarget = (active: Element | null) =>
            active instanceof HTMLElement &&
            (active.tagName === "INPUT" ||
                active.tagName === "TEXTAREA" ||
                active.isContentEditable);

        const handleKeyDown = (event: KeyboardEvent) => {
            if (event.key === "Escape") {
                if (
                    event.defaultPrevented ||
                    hasOpenSmartSelect() ||
                    hasOpenKeyboardOverlay() ||
                    (event.target instanceof Element &&
                        event.target.closest("[data-grid-keyboard-overlay]")) ||
                    isFromTextEditor(event) ||
                    isEditableTarget(document.activeElement)
                )
                    return;
                if (selectionRangeRef.current === null && selectedRowIds.length === 0) return;
                event.preventDefault();
                event.stopImmediatePropagation();
                // Same path as the row-selection reset: clears the range,
                // repaints the overlay and drops revo-grid's stale focus restore.
                clearGridSelection();
                setSelectedRowIds([]);
                rowSelectionAnchorRef.current = null;
                return;
            }
            if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
            // event.code — the physical key: works in any layout
            // (in Russian event.key gives «с»/«м»/«ч»/«ф»).
            // Ctrl+V is intentionally NOT intercepted: the native paste event
            // (the window "paste" listener below) carries the text without the
            // clipboard-read confirmation prompt Chrome shows for
            // navigator.clipboard.readText().
            if (event.code !== "KeyC" && event.code !== "KeyX" && event.code !== "KeyA") return;
            if (isFromTextEditor(event)) return;
            const grid = gridRef.current;
            if (!grid) return;
            // A cell click can leave the focus on body (focuscell →
            // re-render → blur), so a live selection routes the shortcut to
            // the grid even without grid focus.
            if (!gridAdapter.isTarget(event) && selectionRangeRef.current === null) return;
            event.preventDefault();
            if (event.code === "KeyA") {
                // Listen in the capture phase to intercept Ctrl+A before revo-grid's
                // built-in select-all (it selects headers and tears the frame).
                // stopImmediatePropagation — reliably silences other
                // document listeners (incl. revo-grid itself), in any order.
                event.stopImmediatePropagation();
                if (!isChunkedSection(section)) void selectAllCells();
            } else if (event.code === "KeyC") {
                void copySelection();
            } else {
                void cutSelection();
            }
        };
        // capture: intercept Ctrl+A before revo-grid.
        document.addEventListener("keydown", handleKeyDown, true);
        return () => document.removeEventListener("keydown", handleKeyDown, true);
    }, [clearGridSelection, copySelection, cutSelection, selectAllCells, section, selectedRowIds]);
}
