import type { ColumnDescriptor, SelectOption } from "@/shared/grid/grid-config";
import { text } from "@/shared/grid/grid-config-descriptors";

/**
 * Columns of «Мэппинги номенклатурных групп».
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
    uomOptionsForRow: (row: Record<string, unknown>) => SelectOption[],
): ColumnDescriptor[] {
    return [
        // Never pin this column: a selection started in `colPinStart` cannot
        // extend into the scrolling viewport in RevoGrid, so the whole row
        // could not be selected from the first cell.
        text("userValue", "Пользовательское значение", 320),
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
            optionsForRow: uomOptionsForRow,
            displayKey: "uomShortname",
            emptyLabel: "Не задано",
            allowsNull: true,
            // The same hint/tooltip pattern as logistics' dependent vehicle
            // cell: until a reference group is chosen there is no unit to pick.
            cellTitle: (row: Record<string, unknown>) =>
                String(row.productGroupId ?? "")
                    ? undefined
                    : "Сначала выберите справочное значение (номенклатурную группу).",
        },
        {
            key: "orgId",
            label: "Актив",
            width: 240,
            kind: "select",
            options: orgs,
            displayKey: "orgPrefixRu",
        },
        { key: "periodStart", label: "Начало периода", width: 160, kind: "date" },
        { key: "periodEnd", label: "Конец периода", width: 160, kind: "date" },
        // createdAt/updatedAt/updatedBy are SERVICE columns: the shared grid
        // appends them only when «Показать служебные столбцы» is on. Declaring
        // them here too duplicated every audit column in the header.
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
    row: Record<string, unknown>,
    field: MappingsEditableField,
    value: string,
    options: Record<"productGroupId" | "uomId" | "orgId", SelectOption[]>,
): Record<string, unknown> {
    const displayKeys: Record<string, string> = {
        productGroupId: "productGroupName",
        uomId: "uomShortname",
        orgId: "orgPrefixRu",
    };
    const displayKey = displayKeys[field];
    if (displayKey === undefined) return {};
    if (!value) return { [displayKey]: "" };
    const option = options[field as "productGroupId" | "uomId" | "orgId"]?.find(
        (item) => item.value === value,
    );
    return { [displayKey]: option?.label ?? String(row[displayKey] ?? "") };
}
