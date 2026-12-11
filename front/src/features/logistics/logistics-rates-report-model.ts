import { logisticsRateDescriptors } from "@/features/logistics/logistics-rates-descriptors";
import type { LogisticsRateRow } from "@/shared/api/logistics";
import type { ColumnDescriptor, GridRow } from "@/shared/grid/grid-config";
import { toGridRow } from "@/shared/ui/text-helpers";

export type LogisticsReportPeriod = { periodDate: string; rows: LogisticsRateRow[] };

const COST_FIELDS = [
    "freightRateRub",
    "freightRateUsd",
    "pprRateRub",
    "pprRateUsd",
    "deliveryRateRub",
    "deliveryRateUsd",
    "netRateRub",
    "netRateUsd",
] as const;
const COST_FIELD_SET: ReadonlySet<string> = new Set(COST_FIELDS);
const OMIT_FIELDS = new Set(["note", "deviationRub", "deviationUsd", "deviationPercent"]);
const EMPTY_OPTIONS = {
    assets: [],
    countries: [],
    transportTypes: [],
    productGroups: [],
    routePoints: [],
    vehicleOptionsForRow: () => [],
    includeAsset: true,
};

export function reportCellKey(period: string, field: string): string {
    return `report_${period.slice(0, 7).replace("-", "_")}_${field}`;
}

export function reportMonthLabel(period: string): string {
    const [year, month] = period.split("-").map(Number);
    const name = new Intl.DateTimeFormat("ru-RU", { month: "long", timeZone: "UTC" }).format(
        new Date(Date.UTC(year!, month! - 1, 1)),
    );
    return `${name.charAt(0).toUpperCase()}${name.slice(1)} ${year}`;
}

export function reportDescriptors(periods: readonly string[]): ColumnDescriptor[] {
    const original = logisticsRateDescriptors(EMPTY_OPTIONS);
    const route = original.filter(
        (column) => !COST_FIELD_SET.has(column.key) && !OMIT_FIELDS.has(column.key),
    );
    const costs = original.filter((column) => COST_FIELD_SET.has(column.key));
    return [
        ...route,
        ...periods.flatMap((period) =>
            costs.map((column) => ({
                ...column,
                key: reportCellKey(period, column.key),
                path: [reportMonthLabel(period), ...(column.path ?? [])],
                readOnly: true,
            })),
        ),
    ];
}

/** Each route occurs once, with values only in months where it exists. */
export function reportRows(periods: readonly LogisticsReportPeriod[]): GridRow[] {
    const rows = new Map<string, GridRow>();
    for (const period of periods) {
        for (const rate of period.rows) {
            const previous = rows.get(rate.id);
            const row = { ...previous, ...toGridRow(rate) };
            for (const field of COST_FIELDS)
                row[reportCellKey(period.periodDate, field)] = rate[field];
            rows.set(rate.id, row);
        }
    }
    return [...rows.values()];
}
