import { beforeEach, describe, expect, test } from "bun:test";

import { act, cleanup, renderHook } from "@testing-library/react";

import {
    clearDraftRow,
    draftRowScope,
    readDraftRow,
    useDraftRowState,
    writeDraftRow,
} from "../draft-row-store";

type Draft = { name?: string; note?: string };
const empty = (): Draft => ({});

describe("draft row store", () => {
    beforeEach(() => {
        cleanup();
    });

    test("keeps scopes separate and restores a draft after a remount", () => {
        const first = draftRowScope("logistics", "logisticsUsers");
        const second = draftRowScope("mappings", "mappingsUsers");
        clearDraftRow(first);
        clearDraftRow(second);

        const mounted = renderHook(() => useDraftRowState<Draft>(first, empty));
        act(() => mounted.result.current[1]({ name: "Иван" }));
        expect(mounted.result.current[0]).toEqual({ name: "Иван" });

        mounted.unmount();
        const remounted = renderHook(() => useDraftRowState<Draft>(first, empty));
        expect(remounted.result.current[0]).toEqual({ name: "Иван" });

        const other = renderHook(() => useDraftRowState<Draft>(second, empty));
        expect(other.result.current[0]).toEqual({});
    });

    test("swaps drafts when a mounted component changes scope", () => {
        const first = draftRowScope("raw_materials", "assets");
        const second = draftRowScope("raw_materials", "users");
        clearDraftRow(first);
        clearDraftRow(second);
        writeDraftRow(first, { name: "Ассет" });
        writeDraftRow(second, { name: "Пользователь" });

        const { result, rerender } = renderHook(
            ({ scope }) => useDraftRowState<Draft>(scope, empty),
            { initialProps: { scope: first } },
        );
        expect(result.current[0]).toEqual({ name: "Ассет" });

        rerender({ scope: second });
        expect(result.current[0]).toEqual({ name: "Пользователь" });

        rerender({ scope: first });
        expect(result.current[0]).toEqual({ name: "Ассет" });
    });

    test("forgets a draft explicitly", () => {
        const scope = draftRowScope("kppk", "kppkCosts", "excise");
        writeDraftRow(scope, { name: "Временное" });
        expect(readDraftRow(scope, empty)).toEqual({ name: "Временное" });
        clearDraftRow(scope);
        expect(readDraftRow(scope, empty)).toEqual({});
    });
});
