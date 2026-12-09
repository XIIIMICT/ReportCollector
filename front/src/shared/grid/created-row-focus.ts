import type { ColumnRegular } from "@revolist/react-datagrid";

import type { GridRow } from "./grid-config-types";

/**
 * Resolve a just-created row to the cell one column right of the editor.
 *
 * The row id is the only stable identity: a create reloads the source and an
 * active sort may move the new row anywhere. Both indexes therefore come from
 * the VISIBLE source (screen order) and the current column list — never from
 * the raw `rows` array, whose order RevoGrid does not use.
 */
export function findCreatedFocusCell(
    visible: readonly GridRow[],
    rowId: string,
    columns: readonly ColumnRegular[],
    columnKey: string,
): { x: number; y: number } | null {
    const y = visible.findIndex((row) => String(row.id) === rowId);
    const x = columns.findIndex((column) => column.prop === columnKey);
    return y < 0 || x < 0 ? null : { x, y };
}
