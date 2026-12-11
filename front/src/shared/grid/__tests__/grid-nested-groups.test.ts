import { expect, test } from "bun:test";

import { buildGridColumns, exportColumnsFromGrid, markFilterableColumns } from "../grid-config";
import type { ColumnDescriptor, GridColumnContext } from "../grid-config";

const descriptor = (key: string, path: string[] = []): ColumnDescriptor => ({
    key,
    label: key,
    path,
    width: 120,
    kind: "text",
});

const descriptors = [
    descriptor("plain"),
    descriptor("usd", ["January", "Freight"]),
    descriptor("eur", ["January", "Freight"]),
    descriptor("rub", ["January", "Insurance"]),
    descriptor("total", ["January"]),
    descriptor("feb", ["February", "Freight"]),
    descriptor("last"),
    descriptor("again", ["January", "Freight"]),
];

const context: GridColumnContext = {
    isAdmin: true,
    showAssetColumn: true,
    showServiceColumns: false,
    keycloakEnabled: false,
    readOnly: false,
    hasBaseline: false,
    assets: [],
    deliveryBases: [],
    selectedRowIds: new Set(),
    remoteLocks: new Map(),
    remoteCellInfo: new Map(),
    onBooleanChange: () => {},
    descriptors,
};

test("groups contiguous paths recursively while preserving leaves, pinning and headers", () => {
    const columns = buildGridColumns("logisticsRates", {
        ...context,
        hiddenKeys: new Set(["eur"]),
        pinnedKeys: new Set(["usd"]),
    });
    const shape = (items: typeof columns): unknown[] =>
        items.map((item) =>
            "children" in item && item.children
                ? [item.name, shape(item.children)]
                : (item as { prop?: unknown }).prop,
        );
    expect(shape(columns)).toEqual([
        "plain",
        ["January", [["Freight", ["usd"]], ["Insurance", ["rub"]], "total"]],
        ["February", [["Freight", ["feb"]]]],
        "last",
        ["January", [["Freight", ["again"]]]],
    ]);
    const january = columns[1] as unknown as {
        columnProperties: () => unknown;
        children: {
            columnProperties: () => unknown;
            children: {
                pin?: string;
                filter?: unknown;
                size?: number;
                columnTemplate: (
                    h: (tag: string, props: object, children: unknown[]) => unknown,
                    cell: { name: string },
                ) => unknown;
            }[];
        }[];
    };
    const freight = january.children[0]!;
    const usd = freight.children[0]!;
    expect(january.columnProperties()).toEqual({
        className: "report-header-cell--outer-top",
        "data-group": "January",
    });
    expect(freight.columnProperties()).toEqual({ "data-group": "Freight" });
    expect(usd.pin).toBe("colPinStart");
    markFilterableColumns(columns, descriptors);
    expect(usd.filter).toBe(false);
    expect(
        usd.columnTemplate(
            (tag: string, props: object, children: unknown[]) => ({ tag, props, children }),
            { name: "USD" },
        ),
    ).toEqual({
        tag: "span",
        props: { class: "report-header__title", "data-prop": "usd", "data-header": "true" },
        children: ["USD"],
    });
    usd.size = 240;
    const exported = exportColumnsFromGrid(
        "logisticsRates",
        true,
        false,
        columns,
        false,
        descriptors,
    );
    expect(exported.find((column) => column.key === "usd")?.headerPath).toEqual([
        "January",
        "Freight",
        "usd",
    ]);
    expect(exported.find((column) => column.key === "usd")?.width).toBeGreaterThan(
        exported.find((column) => column.key === "eur")!.width,
    );
});

test("omits nested groups when all their leaves are hidden", () => {
    const columns = buildGridColumns("logisticsRates", {
        ...context,
        hiddenKeys: new Set(["usd", "eur", "rub", "total"]),
    });
    expect(columns[1]?.name).toBe("February");
});
