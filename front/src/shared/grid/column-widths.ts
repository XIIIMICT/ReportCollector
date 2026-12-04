/**
 * Per-project, per-section column widths shared by every `DataGrid`.
 *
 * The renovation plan grid has its own persistence; every other form kept
 * resized widths only in a ref, so a page reload silently restored the default
 * sizes. This module gives the shared grid the same behaviour.
 */

const STORAGE_PREFIX = "rc:column-widths:";

export function columnWidthsStorageKey(project: string, section: string): string {
    return `${STORAGE_PREFIX}${project}:${section}`;
}

/** `{prop: width}` — one JSON value per section, cleared as a single key. */
export function loadColumnWidths(project: string, section: string): Map<string, number> {
    const widths = new Map<string, number>();
    if (typeof window === "undefined") return widths;
    try {
        const raw = window.localStorage.getItem(columnWidthsStorageKey(project, section));
        if (!raw) return widths;
        const parsed: unknown = JSON.parse(raw);
        if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) return widths;
        for (const [prop, width] of Object.entries(parsed)) {
            if (typeof width === "number" && Number.isFinite(width) && width > 0) {
                widths.set(prop, width);
            }
        }
    } catch {
        // A malformed entry must never break the grid.
    }
    return widths;
}

export function saveColumnWidths(
    project: string,
    section: string,
    widths: Map<string, number>,
): void {
    if (typeof window === "undefined") return;
    try {
        window.localStorage.setItem(
            columnWidthsStorageKey(project, section),
            JSON.stringify(Object.fromEntries(widths)),
        );
    } catch {
        // Private mode / quota: resizing still works for this session.
    }
}

export function clearColumnWidths(project: string, section: string): void {
    if (typeof window === "undefined") return;
    try {
        window.localStorage.removeItem(columnWidthsStorageKey(project, section));
    } catch {
        // Nothing to do — the in-memory reset still applies.
    }
}
