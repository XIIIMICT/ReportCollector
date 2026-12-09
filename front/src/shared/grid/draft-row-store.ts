"use client";

import { useCallback, useEffect, useState } from "react";

/**
 * Half-filled «add record» rows, remembered per table while the app is open.
 *
 * Switching a section tab changes the grid's scope and, in several projects,
 * remounts the section component. Both used to drop the row the operator had
 * started filling in. The draft is working state (not a server record and not
 * a URL filter), so it lives in memory here, keyed by project + section (+ an
 * optional scope suffix such as a report month or the КППК view shape).
 *
 * In-memory on purpose: a draft typed a week ago must not reappear on a fresh
 * page load. Header-filter drafts are a different thing — they are persisted
 * in `localStorage` by `use-grid-column-filters.ts`.
 */
const drafts = new Map<string, unknown>();

/** Compose the key of one table's draft. */
export function draftRowScope(project: string, section: string, suffix = ""): string {
    return suffix ? `${project}:${section}:${suffix}` : `${project}:${section}`;
}

/** Read a remembered draft, creating it from `fallback` on first use. */
export function readDraftRow<T>(scope: string, fallback: () => T): T {
    if (!drafts.has(scope)) drafts.set(scope, fallback());
    return drafts.get(scope) as T;
}

/** Remember a draft. Called on every change by `useDraftRowState`. */
export function writeDraftRow<T>(scope: string, draft: T): void {
    drafts.set(scope, draft);
}

/** Forget a draft. Only useful together with resetting the component state. */
export function clearDraftRow(scope: string): void {
    drafts.delete(scope);
}

/**
 * `useState` replacement for a draft row that survives tab switches.
 *
 * A mounted component whose `scope` changes (Сырьё, Ремонт) swaps in that
 * scope's remembered draft during render; a remounted component (КППК,
 * Логистика, Мэппинги) restores it in the lazy initializer. Every change is
 * mirrored back to the store.
 */
export function useDraftRowState<T>(scope: string, fallback: () => T) {
    const [state, setState] = useState<{ scope: string; draft: T }>(() => ({
        scope,
        draft: readDraftRow(scope, fallback),
    }));

    if (state.scope !== scope) {
        setState({ scope, draft: readDraftRow(scope, fallback) });
    }

    useEffect(() => {
        writeDraftRow(state.scope, state.draft);
    }, [state]);

    const setDraft = useCallback(
        (next: T | ((previous: T) => T)) =>
            setState((previous) => ({
                scope,
                draft:
                    typeof next === "function" ? (next as (value: T) => T)(previous.draft) : next,
            })),
        [scope],
    );

    return [state.draft, setDraft] as const;
}
