import { expect, test } from "bun:test";

import type { ColumnRegular } from "@revolist/react-datagrid";

import { findCreatedFocusCell } from "../created-row-focus";
import type { GridRow } from "../grid-config-types";

const columns = [
    { prop: "email" },
    { prop: "fullname" },
    { prop: "role" },
] as unknown as ColumnRegular[];

function row(id: string): GridRow {
    return { id, rowState: "unchanged", changedFields: [], isDeleted: false };
}

test("a created row is resolved by id through the VISIBLE order, not the source order", () => {
    // Ascending sort moved the new row above the add-row; the raw `rows` array
    // still has it last. Reusing the source index would focus another member.
    const visible = [row("created"), row("b"), row("a"), row("new:users")];
    expect(findCreatedFocusCell(visible, "created", columns, "fullname")).toEqual({ x: 1, y: 0 });
});

test("a descending sort that moves the new row to the middle also resolves", () => {
    const visible = [row("z"), row("created"), row("a")];
    expect(findCreatedFocusCell(visible, "created", columns, "role")).toEqual({ x: 2, y: 1 });
});

test("no row or no column means no focus change", () => {
    expect(findCreatedFocusCell([row("a")], "created", columns, "fullname")).toBeNull();
    expect(findCreatedFocusCell([row("created")], "created", columns, "missing")).toBeNull();
});
