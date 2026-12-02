import type { ColumnDescriptor, GridRow, SelectOption } from "@/shared/grid/grid-config";
import { fixed, text } from "@/shared/grid/grid-config-descriptors";

/**
 * Columns of «Мэппинги групп продукции».
 *
 * The three reference cells are UUIDs in the row but labels on screen: the
 * server resolves them from `dict` and sends the display text in a sibling
 * field (`displayKey`). The grid's `select` editor writes the option's `id`
 * (the UUID), so the client never has to look the label up again — a
 * soft-deleted dictionary row keeps its «УДАЛЕНО: …» label from the server.
 */
export function mappingsRowDescriptors(
    productGroups: SelectOption[],
    uom: SelectOption[],
    orgs: SelectOption[],
): ColumnDescriptor[] {
    return [
        { ...text("userValue", "Пользовательское значение", 320), pinned: true },
        {
            key: "productGroupId",
            label: "Справочное значение",
            width: 300,
            kind: "select",
            options: productGroups,
            displayKey: "productGroupName",
        },
        {
            key: "uomId",
            label: "Единица измерения",
            width: 190,
            kind: "select",
            options: uom,
            displayKey: "uomShortname",
        },
        {
            key: "orgId",
            label: "Актив",
            width: 240,
            kind: "select",
            options: orgs,
            displayKey: "orgShortname",
        },
        { key: "periodStart", label: "Начало периода", width: 160, kind: "date" },
        { key: "periodEnd", label: "Конец периода", width: 160, kind: "date" },
        { ...fixed("createdAt", "Время добавления", 190), kind: "datetime", exportable: true },
        { ...fixed("updatedAt", "Время редактирования", 190), kind: "datetime", exportable: true },
        { ...fixed("updatedBy", "Автор последней редакции", 260), exportable: true },
    ];
}

/** The wire field names the grid may commit for one mapping row. */
export const MAPPINGS_EDITABLE_FIELDS = [
    "userValue",
    "productGroupId",
    "uomId",
    "orgId",
    "periodStart",
    "periodEnd",
] as const;

export type MappingsEditableField = (typeof MAPPINGS_EDITABLE_FIELDS)[number];

/** Fill the server's display fields after a remote or local reference edit. */
export function mappingDisplayPatch(
    row: GridRow,
    field: MappingsEditableField,
    value: string,
    options: Record<"productGroupId" | "uomId" | "orgId", SelectOption[]>,
): Partial<GridRow> {
    const displayKeys: Record<string, string> = {
        productGroupId: "productGroupName",
        uomId: "uomShortname",
        orgId: "orgShortname",
    };
    const displayKey = displayKeys[field];
    if (displayKey === undefined) return {};
    const option = options[field as "productGroupId" | "uomId" | "orgId"]?.find(
        (item) => item.value === value,
    );
    return { [displayKey]: option?.label ?? String(row[displayKey] ?? "") };
}
