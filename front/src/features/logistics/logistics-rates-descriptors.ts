import type { ColumnDescriptor, GridRow, SelectOption } from "@/shared/grid/grid-config";

/**
 * The «Ставки» column set.
 *
 * The reference columns are `select` columns whose stored value is the source
 * UUID and whose cell text comes from the row's display field (`assetName`,
 * `countryFromName`, …). The server prefixes a soft-deleted reference with
 * «УДАЛЕНО: », so the cell must render the row's label — not a fresh lookup in
 * the options of the active dictionary.
 */
export type LogisticsRateDescriptorOptions = {
    assets: SelectOption[];
    countries: SelectOption[];
    transportTypes: SelectOption[];
    /** «Номенклатурная группа» options: `name (code)`, like «Мэппинги». */
    productGroups: SelectOption[];
    /** Route points: `name (code)`; A and B never offer the same value. */
    routePoints: SelectOption[];
    /** Vehicle types valid for the row's transport type. */
    vehicleOptionsForRow: (row: GridRow) => SelectOption[];
    /** The «Актив» column is hidden for an asset worker (the server stamps it). */
    includeAsset: boolean;
};

/** Shown on hover over «Тип подвижного состава» until a transport type is set. */
export const VEHICLE_NEEDS_TRANSPORT =
    "Выберите тип транспортного средства, прежде чем заполнить это поле";

function rateNumber(key: string, label: string, width: number, path?: string[]): ColumnDescriptor {
    return {
        key,
        label,
        ...(path && { path }),
        width,
        kind: "number",
        decimals: 2,
    };
}

function rateCalculated(
    key: string,
    label: string,
    width: number,
    path?: string[],
): ColumnDescriptor {
    return {
        key,
        label,
        ...(path && { path }),
        width,
        kind: "calculated",
        fixed: true,
        decimals: 2,
    };
}

/** The route is global: editing it in one period would rewrite history. */
const ROUTE_FIELD_KEYS = new Set([
    "assetId",
    "productGroupId",
    "dangerous",
    "etsng",
    "priceKind",
    "direction",
    "countryFromId",
    "originPointId",
    "countryToId",
    "destinationPointId",
    "transportTypeId",
    "vehicleTypeId",
    "loadingTons",
]);

export function logisticsRateDescriptors(
    options: LogisticsRateDescriptorOptions,
): ColumnDescriptor[] {
    const assetColumn: ColumnDescriptor[] = options.includeAsset
        ? [
              {
                  key: "assetId",
                  label: "Актив",
                  width: 190,
                  kind: "select",
                  options: options.assets,
                  displayKey: "assetName",
              },
          ]
        : [];
    const descriptors: ColumnDescriptor[] = [
        ...assetColumn,
        {
            key: "productGroupId",
            label: "Номенклатурная группа",
            width: 260,
            kind: "select",
            options: options.productGroups,
            displayKey: "productGroupName",
            emptyLabel: "Не задано",
            allowsNull: true,
        },
        {
            key: "dangerous",
            label: "Опасный",
            width: 110,
            kind: "boolean",
            readOnly: true,
            fixed: true,
            calculatedText: true,
        },
        {
            key: "etsng",
            label: "ЕТСНГ",
            width: 120,
            kind: "text",
            readOnly: true,
            fixed: true,
            calculatedText: true,
        },
        {
            key: "priceKind",
            label: "Индикатив",
            width: 140,
            kind: "select",
            options: [
                { value: "INDICATIVE", label: "Индикатив" },
                { value: "PRICE", label: "Прайс" },
            ],
        },
        {
            key: "direction",
            label: "Направление",
            width: 140,
            kind: "text",
            fixed: true,
            calculatedText: true,
        },
        {
            key: "countryFromId",
            label: "Страна отправления",
            width: 200,
            kind: "select",
            options: options.countries,
            readOnly: true,
            calculatedText: true,
            displayKey: "countryFromName",
        },
        {
            key: "originPointId",
            label: "Пункт отправления (А)",
            width: 220,
            kind: "select",
            options: options.routePoints,
            optionsForRow: (row) =>
                options.routePoints.filter((option) => option.value !== row.destinationPointId),
            displayKey: "originPoint",
            emptyLabel: "Не задан",
            allowsNull: true,
        },
        {
            key: "countryToId",
            label: "Страна назначения",
            width: 200,
            kind: "select",
            options: options.countries,
            readOnly: true,
            calculatedText: true,
            displayKey: "countryToName",
        },
        {
            key: "destinationPointId",
            label: "Пункт назначения (Б)",
            width: 220,
            kind: "select",
            options: options.routePoints,
            optionsForRow: (row) =>
                options.routePoints.filter((option) => option.value !== row.originPointId),
            displayKey: "destinationPoint",
            emptyLabel: "Не задан",
            allowsNull: true,
        },
        {
            key: "transportTypeId",
            label: "Тип транспорта",
            width: 230,
            kind: "select",
            options: options.transportTypes,
            displayKey: "transportTypeName",
        },
        {
            key: "vehicleTypeId",
            label: "Тип подвижного состава",
            width: 210,
            kind: "select",
            displayKey: "vehicleTypeName",
            optionsForRow: options.vehicleOptionsForRow,
            cellTitle: (row) =>
                String(row.transportTypeId ?? "") === "" ? VEHICLE_NEEDS_TRANSPORT : undefined,
        },
        rateNumber("loadingTons", "Загрузка в ТС, т", 150),
        rateNumber("freightRateRub", "руб./т", 120, ["Ставка фрахта"]),
        // Either currency can be typed; the server recomputes its counterpart.
        rateNumber("freightRateUsd", "дол./т", 120, ["Ставка фрахта"]),
        rateNumber("pprRateRub", "руб./т", 110, ["Ставка ППР"]),
        rateNumber("pprRateUsd", "дол./т", 110, ["Ставка ППР"]),
        rateNumber("deliveryRateRub", "руб./т", 110, ["Отправка из А до Б"]),
        rateNumber("deliveryRateUsd", "дол./т", 110, ["Отправка из А до Б"]),
        rateCalculated("netRateRub", "руб./т", 110, ["Ставка за 1 тонну нетто без НДС"]),
        rateCalculated("netRateUsd", "дол./т", 110, ["Ставка за 1 тонну нетто без НДС"]),
        { key: "note", label: "Примечание", width: 240, kind: "text" },
        rateCalculated("deviationRub", "руб. без НДС", 140, ["Отклонение к предыдущему месяцу"]),
        rateCalculated("deviationUsd", "дол. без НДС", 140, ["Отклонение к предыдущему месяцу"]),
        rateCalculated("deviationPercent", "%", 100, ["Отклонение к предыдущему месяцу"]),
    ];
    // The route is global and immutable on SAVED rows, but the trailing add-row
    // is exactly where the route half is authored. `readOnly` would also lock
    // that draft (the server already refuses edits to saved route cells), so use
    // the grid's «creation fields only» flag instead: editable in the add-row,
    // read-only everywhere else.
    return descriptors.map((descriptor) =>
        ROUTE_FIELD_KEYS.has(descriptor.key)
            ? { ...descriptor, placeholderOnly: true }
            : descriptor,
    );
}
