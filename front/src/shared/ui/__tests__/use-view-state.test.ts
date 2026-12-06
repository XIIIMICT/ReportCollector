import { describe, expect, test } from "bun:test";

import { act, cleanup, renderHook } from "@testing-library/react";

import {
    DEFAULT_VIEW_STATE,
    clearStoredViewState,
    readStoredViewState,
    useViewState,
} from "@/shared/ui/use-view-state";

describe("view state persistence", () => {
    test("a missing entry falls back to the defaults", () => {
        clearStoredViewState("raw_materials");
        expect(readStoredViewState("raw_materials")).toEqual(DEFAULT_VIEW_STATE);
    });

    test("a stored value is read back", () => {
        window.localStorage.setItem(
            "reportcollector:view:raw_materials",
            JSON.stringify({
                headerPinned: false,
                showServiceColumns: true,
                fillDirection: "horizontal",
            }),
        );
        expect(readStoredViewState("raw_materials")).toEqual({
            headerPinned: false,
            showServiceColumns: true,
            fillDirection: "horizontal",
        });
        clearStoredViewState("raw_materials");
    });

    test("a partially written entry keeps the defaults for the missing field", () => {
        window.localStorage.setItem(
            "reportcollector:view:renovation",
            JSON.stringify({ headerPinned: false }),
        );
        expect(readStoredViewState("renovation")).toEqual({
            headerPinned: false,
            showServiceColumns: DEFAULT_VIEW_STATE.showServiceColumns,
            fillDirection: DEFAULT_VIEW_STATE.fillDirection,
        });
        clearStoredViewState("renovation");
    });

    test("corrupted JSON does not throw", () => {
        window.localStorage.setItem("reportcollector:view:kppk", "{not json");
        expect(readStoredViewState("kppk")).toEqual(DEFAULT_VIEW_STATE);
        clearStoredViewState("kppk");
    });

    test("projects do not share their view state", () => {
        window.localStorage.setItem(
            "reportcollector:view:raw_materials",
            JSON.stringify({ headerPinned: false, showServiceColumns: true }),
        );
        expect(readStoredViewState("kppk")).toEqual(DEFAULT_VIEW_STATE);
        clearStoredViewState("raw_materials");
    });
});

test("row density switches between 18 and 36 and persists across mounts", () => {
    const key = "reportcollector:table-dimensions:row-height-test";
    window.localStorage.removeItem(key);
    const { result, unmount } = renderHook(() => useViewState("row-height-test"));
    expect(result.current.rowHeight).toBe(36);
    act(() => result.current.setRowHeight(18));
    expect(result.current.rowHeight).toBe(18);
    unmount();
    const restored = renderHook(() => useViewState("row-height-test"));
    expect(restored.result.current.rowHeight).toBe(18);
    act(() => restored.result.current.setRowHeight(72));
    expect(restored.result.current.rowHeight).toBe(18);
    act(() => restored.result.current.setRowHeight(36));
    expect(restored.result.current.rowHeight).toBe(36);
    act(() => restored.result.current.setRowHeight(18));
    act(() => restored.result.current.resetRowHeight());
    expect(restored.result.current.rowHeight).toBe(36);
    cleanup();
    window.localStorage.removeItem(key);
});

test("fill direction defaults to vertical and persists across mounts", () => {
    const key = "reportcollector:view:fill-direction-test";
    window.localStorage.removeItem(key);
    const { result, unmount } = renderHook(() => useViewState("fill-direction-test"));
    expect(result.current.fillDirection).toBe("vertical");
    act(() => result.current.setFillDirection("horizontal"));
    expect(result.current.fillDirection).toBe("horizontal");
    unmount();
    const restored = renderHook(() => useViewState("fill-direction-test"));
    expect(restored.result.current.fillDirection).toBe("horizontal");
    act(() => restored.result.current.setFillDirection("vertical"));
    expect(restored.result.current.fillDirection).toBe("vertical");
    cleanup();
    window.localStorage.removeItem(key);
});

test("an invalid stored fill direction falls back to the default", () => {
    window.localStorage.setItem(
        "reportcollector:view:bad-fill-test",
        JSON.stringify({
            headerPinned: true,
            showServiceColumns: false,
            fillDirection: "diagonal",
        }),
    );
    expect(readStoredViewState("bad-fill-test").fillDirection).toBe("vertical");
    clearStoredViewState("bad-fill-test");
});

test("old arbitrary row heights fall back to the default density", () => {
    const key = "reportcollector:table-dimensions:legacy-row-height-test";
    window.localStorage.setItem(key, JSON.stringify({ rowHeight: 72 }));
    const { result } = renderHook(() => useViewState("legacy-row-height-test"));
    expect(result.current.rowHeight).toBe(36);
    act(() => result.current.setRowHeight(17));
    expect(result.current.rowHeight).toBe(36);
    cleanup();
    window.localStorage.removeItem(key);
});
