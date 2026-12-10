import { describe, expect, test } from "bun:test";

import { buildTreeRowNumbers, sortRowsBySorting } from "../tree-row-numbering";

type Row = { id: string; parentId: string | null; childCount: number; name: string };

const rows: Row[] = [
    { id: "root-b", parentId: null, childCount: 2, name: "B" },
    { id: "b-child-1", parentId: "root-b", childCount: 0, name: "B1" },
    { id: "b-child-2", parentId: "root-b", childCount: 1, name: "B2" },
    { id: "b-grandchild", parentId: "b-child-2", childCount: 0, name: "B21" },
    { id: "root-a", parentId: null, childCount: 0, name: "A" },
];

describe("tree row numbering", () => {
    test("numbers parents before their direct children, grandchildren after them", () => {
        const numbers = buildTreeRowNumbers(rows);
        expect(numbers.get("root-b")).toBe(1);
        expect(numbers.get("b-child-1")).toBe(2);
        expect(numbers.get("b-child-2")).toBe(3);
        expect(numbers.get("b-grandchild")).toBe(4);
        expect(numbers.get("root-a")).toBe(5);
    });

    test("a missing parent promotes the row to a root", () => {
        const numbers = buildTreeRowNumbers([
            { id: "child", parentId: "absent", childCount: 0, name: "C" },
            { id: "root", parentId: null, childCount: 0, name: "R" },
        ]);
        expect(numbers.get("child")).toBe(1);
        expect(numbers.get("root")).toBe(2);
    });

    test("sorting uses the active levels in priority order and keeps ties stable", () => {
        const ordered = sortRowsBySorting(rows, [
            { prop: "childCount", order: "asc" },
            { prop: "name", order: "asc" },
        ]);
        expect(ordered.map((row) => row.id)).toEqual([
            "root-a",
            "b-child-1",
            "b-grandchild",
            "b-child-2",
            "root-b",
        ]);
        const numbers = buildTreeRowNumbers(ordered);
        expect(numbers.get("root-a")).toBe(1);
        expect(numbers.get("root-b")).toBe(2);
        expect(numbers.get("b-child-1")).toBe(3);
    });

    test("descending reverses the value comparison", () => {
        expect(
            sortRowsBySorting(rows, [{ prop: "childCount", order: "desc" }]).map(
                (row) => row.id,
            )[0],
        ).toBe("root-b");
    });
});
