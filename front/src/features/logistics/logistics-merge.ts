import type { MergeData } from "@revolist/rv-pro-trial";

import type {
    LogisticsCountryRow,
    LogisticsRegionRow,
    LogisticsTransportRow,
} from "@/shared/api/logistics";

/**
 * Merge the FIRST column over consecutive rows of one group.
 *
 * The backend returns the rows already grouped (market/type, then the sorted
 * label), so a run of consecutive rows with the same key becomes one tall left
 * cell. `disabled` covers both a user sorting (which reorders the rows) and any
 * active column filter (which hides rows inside a run): the merged ranges are
 * computed over the data array, so they cannot follow a filtered view.
 */
function groupedColumnMerges<T>(
    rows: readonly T[],
    groupKey: (row: T) => string,
    disabled: boolean,
    columns: readonly number[] = [0],
): MergeData[] {
    if (disabled) return [];
    const sweeps: MergeData[] = [];
    let start = -1;
    const push = (from: number, to: number) => {
        if (from < 0 || to - from < 2) return;
        for (const column of columns) sweeps.push({ row: from, column, rowSpan: to - from });
    };
    for (let index = 0; index < rows.length; index += 1) {
        const isGroupStart = index === 0 || groupKey(rows[index]!) !== groupKey(rows[index - 1]!);
        if (!isGroupStart) continue;
        if (start >= 0) push(start, index);
        start = index;
    }
    if (start >= 0) push(start, rows.length);
    return sweeps;
}

/** Merged ranges of the «Тип транспорта» cell in «Типы транспорта и подвижного состава». */
export function transportTypeMerges(
    rows: readonly Pick<LogisticsTransportRow, "transportTypeId">[],
    disabled: boolean,
): MergeData[] {
    return groupedColumnMerges(rows, (row) => row.transportTypeId, disabled);
}

/** Merged ranges of the «Рынок» cell in «Страны». */
export function countryMarketMerges(
    rows: readonly Pick<LogisticsCountryRow, "market">[],
    disabled: boolean,
): MergeData[] {
    return groupedColumnMerges(rows, (row) => row.market, disabled);
}

/**
 * Merged ranges of BOTH district columns in «Субъекты РФ».
 *
 * The reader sorts subjects by district, so a run of consecutive rows with the
 * same district id becomes one tall cell in column 0 and in column 1.
 */
export function districtMerges(
    rows: readonly Pick<LogisticsRegionRow, "districtId">[],
    disabled: boolean,
): MergeData[] {
    return groupedColumnMerges(rows, (row) => row.districtId ?? "", disabled, [0, 1]);
}
