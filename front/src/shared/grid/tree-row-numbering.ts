import { sortableText } from "./grid-format";

export type RowSortLevel = { prop: string; order: "asc" | "desc" };

const COLLATOR = new Intl.Collator("ru-RU", { numeric: true, sensitivity: "base" });

/**
 * Apply the grid's active sort levels to a plain row list.
 *
 * RevoGrid sorts its own source, but the row-number decorator runs before the
 * plugin sees the rows. Sorting here too gives the decorator the same order the
 * operator sees; the plugin's stable sort then keeps that order unchanged.
 */
export function sortRowsBySorting<T extends Record<string, unknown>>(
    rows: readonly T[],
    sorting: readonly RowSortLevel[],
): T[] {
    if (sorting.length === 0) return [...rows];
    const ordered = [...rows];
    ordered.sort((left, right) => {
        for (const { prop, order } of sorting) {
            const a = left[prop];
            const b = right[prop];
            const comparison =
                typeof a === "number" && typeof b === "number"
                    ? a - b
                    : COLLATOR.compare(sortableText(a), sortableText(b));
            if (comparison !== 0) return order === "desc" ? -comparison : comparison;
        }
        return 0;
    });
    return ordered;
}

/**
 * Number a flat parent-linked list in depth-first tree order: a parent keeps
 * its number and its direct children follow it. Rows whose parent is absent
 * from the list are treated as roots, matching the dictionary readers.
 *
 * The tree plugin trims collapsed descendants out of the visible source, so
 * gaps in these numbers are exactly the collapsed rows — no renumbering.
 */
export function buildTreeRowNumbers<Row extends { id: string; parentId?: string | null }>(
    rows: readonly Row[],
): Map<string, number> {
    const ids = new Set(rows.map((row) => row.id));
    const children = new Map<string | null, Row[]>();
    for (const row of rows) {
        const parent = row.parentId && ids.has(row.parentId) ? row.parentId : null;
        const siblings = children.get(parent) ?? [];
        siblings.push(row);
        children.set(parent, siblings);
    }
    const numbers = new Map<string, number>();
    let next = 1;
    const walk = (parent: string | null) => {
        for (const row of children.get(parent) ?? []) {
            if (numbers.has(row.id)) continue;
            numbers.set(row.id, next++);
            walk(row.id);
        }
    };
    walk(null);
    return numbers;
}
