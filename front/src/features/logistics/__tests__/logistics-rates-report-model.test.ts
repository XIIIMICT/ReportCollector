import { expect, test } from "bun:test";

import type { LogisticsRateRow } from "@/shared/api/logistics";

import {
    reportCellKey,
    reportDescriptors,
    reportMonthLabel,
    reportRows,
} from "../logistics-rates-report-model";

const rate = (id: string, value: number): LogisticsRateRow =>
    ({
        id,
        freightRateRub: value,
        freightRateUsd: value / 100,
    }) as LogisticsRateRow;

test("groups each month's four rates and excludes note and deviations", () => {
    const descriptors = reportDescriptors(["2026-01-01", "2026-02-01"]);
    expect(reportMonthLabel("2026-01-01")).toBe("Январь 2026");
    const freight = descriptors.find(
        (item) => item.key === reportCellKey("2026-02-01", "freightRateRub"),
    );
    expect(freight?.path).toEqual(["Февраль 2026", "Ставка фрахта"]);
    expect(descriptors.filter((item) => item.path?.[0] === "Январь 2026")).toHaveLength(8);
    expect(descriptors.some((item) => item.key === "note" || item.key === "deviationRub")).toBe(
        false,
    );
});

test("combines the same route across months and leaves earlier months empty for new routes", () => {
    const rows = reportRows([
        { periodDate: "2026-01-01", rows: [rate("old", 100)] },
        { periodDate: "2026-02-01", rows: [rate("old", 200), rate("new", 300)] },
    ]);
    expect(rows.map((row) => row.id)).toEqual(["old", "new"]);
    expect(rows[0]?.[reportCellKey("2026-01-01", "freightRateRub")]).toBe(100);
    expect(rows[0]?.[reportCellKey("2026-02-01", "freightRateRub")]).toBe(200);
    expect(rows[1]?.[reportCellKey("2026-01-01", "freightRateRub")]).toBeUndefined();
    expect(rows[1]?.[reportCellKey("2026-02-01", "freightRateRub")]).toBe(300);
});
