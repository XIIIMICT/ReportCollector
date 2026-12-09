import { beforeEach, describe, expect, test } from "bun:test";

import { cleanup, renderHook } from "@testing-library/react";

import type { ColumnFilter } from "@/shared/ui/column-filter-facets";

import { columnFiltersStorageKey, useGridColumnFilters } from "../use-grid-column-filters";

const GROUPS_ONLY: Record<string, ColumnFilter> = {
    itemType: { column: "itemType", values: ["Группа"], includeNulls: false },
};
const KEY = columnFiltersStorageKey("logistics", "logisticsProductGroups");

describe("useGridColumnFilters defaults", () => {
    beforeEach(() => {
        cleanup();
        window.localStorage.removeItem(KEY);
    });

    test("applies the default when nothing is remembered", () => {
        const { result } = renderHook(() =>
            useGridColumnFilters("logistics", "logisticsProductGroups", GROUPS_ONLY),
        );
        expect(result.current.filters).toEqual(GROUPS_ONLY);
    });

    test("a remembered set replaces the default as a whole", () => {
        const remembered = {
            name: { column: "name", values: ["Сода"], includeNulls: false },
        };
        window.localStorage.setItem(KEY, JSON.stringify(remembered));
        const { result } = renderHook(() =>
            useGridColumnFilters("logistics", "logisticsProductGroups", GROUPS_ONLY),
        );
        expect(result.current.filters).toEqual(remembered);
    });

    test("switching section reloads that section's default", () => {
        const { result, rerender } = renderHook(
            ({ section }) =>
                useGridColumnFilters(
                    "logistics",
                    section,
                    section === "logisticsProductGroups" ? GROUPS_ONLY : {},
                ),
            { initialProps: { section: "logisticsProductGroups" } },
        );
        expect(result.current.filters).toEqual(GROUPS_ONLY);
        rerender({ section: "logisticsCountries" });
        expect(result.current.filters).toEqual({});
        rerender({ section: "logisticsProductGroups" });
        expect(result.current.filters).toEqual(GROUPS_ONLY);
    });
});
