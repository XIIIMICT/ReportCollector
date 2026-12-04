import { afterEach, expect, test } from "bun:test";

import {
    clearColumnWidths,
    columnWidthsStorageKey,
    loadColumnWidths,
    saveColumnWidths,
} from "../column-widths";

afterEach(() => {
    window.localStorage.clear();
});

test("widths are stored per project and section, not globally", () => {
    expect(columnWidthsStorageKey("mappings", "mappingsRows")).toBe(
        "rc:column-widths:mappings:mappingsRows",
    );
    saveColumnWidths("mappings", "mappingsRows", new Map([["productName", 240]]));
    expect(loadColumnWidths("mappings", "mappingsRows").get("productName")).toBe(240);
    expect(loadColumnWidths("renovation", "mappingsRows").size).toBe(0);
    expect(loadColumnWidths("mappings", "mappingsProducers").size).toBe(0);
});

test("an invalid or malformed entry is ignored instead of breaking the grid", () => {
    window.localStorage.setItem(columnWidthsStorageKey("mappings", "mappingsRows"), "{oops");
    expect(loadColumnWidths("mappings", "mappingsRows").size).toBe(0);
    window.localStorage.setItem(
        columnWidthsStorageKey("mappings", "mappingsRows"),
        JSON.stringify({ name: -5, code: "wide", role: 180 }),
    );
    expect([...loadColumnWidths("mappings", "mappingsRows")]).toEqual([["role", 180]]);
});

test("a widths reset removes the persisted values", () => {
    saveColumnWidths("mappings", "mappingsProductGroups", new Map([["name", 500]]));
    clearColumnWidths("mappings", "mappingsProductGroups");
    expect(
        window.localStorage.getItem(columnWidthsStorageKey("mappings", "mappingsProductGroups")),
    ).toBeNull();
    expect(loadColumnWidths("mappings", "mappingsProductGroups").size).toBe(0);
});
