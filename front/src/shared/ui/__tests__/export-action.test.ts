import { describe, expect, test } from "bun:test";

import { buildExportAction, reconcileExportState } from "../action-items";

/**
 * The export button is available for EVERY table. An empty table still yields
 * a workbook with the header and one blank data row carrying the column types
 * and formulas, so there is no "nothing to export" disabled state.
 */
describe("buildExportAction", () => {
    test("first row-count publication enables export without changing filters or handler", () => {
        const onExport = () => {};
        const initial = { pending: false, rowCount: 0, onExport };
        const loaded = { ...initial, rowCount: 12 };
        const next = reconcileExportState(initial, loaded);
        expect(next).toBe(loaded);
        expect(buildExportAction({ ...next, disabled: false, onPress: () => {} }).disabled).toBe(
            false,
        );
        expect(reconcileExportState(next, { ...loaded })).toBe(next);
        expect(reconcileExportState(next, initial)).toBe(initial);
    });
    const disabledFor = (rowCount: number | undefined, disabled = false) =>
        buildExportAction({ pending: false, disabled, rowCount, onPress: () => {} }).disabled;

    test("a table with rows keeps the export enabled", () => {
        expect(disabledFor(12)).toBe(false);
    });

    test("an empty table is exportable too", () => {
        expect(disabledFor(0)).toBe(false);
    });

    test("an unknown row count does not disable the export", () => {
        expect(disabledFor(undefined)).toBe(false);
    });

    test("an empty table carries no disabled reason", () => {
        const action = buildExportAction({
            pending: false,
            disabled: false,
            rowCount: 0,
            onPress: () => {},
        });
        expect(action.disabledReason).toBeNull();
    });

    test("an explicit disabled flag still disables export", () => {
        expect(disabledFor(3, true)).toBe(true);
    });
});
