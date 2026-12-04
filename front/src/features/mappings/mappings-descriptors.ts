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

/**
 * Columns of «Мэппинги продуктов и производителей».
 *
 * As in the group mapping, every reference keeps its UUID in the cell and its
 * label in a sibling field, so a soft-deleted `dict` row keeps its server label
 * and the grid sorts by what the user sees.
 */
export function producerMappingDescriptors(
    products: SelectOption[],
    orgs: SelectOption[],
): ColumnDescriptor[] {
    return [
        {
            key: "productId",
            label: "Продукт",
            width: 320,
            kind: "select",
            options: products,
            displayKey: "productName",
        },
        {
            key: "resellerId",
            label: "Продавец",
            width: 240,
            kind: "select",
            options: orgs,
            displayKey: "resellerPrefixRu",
        },
        {
            key: "actualProducerId",
            label: "Реальный производитель",
            width: 250,
            kind: "select",
            options: orgs,
            displayKey: "actualProducerPrefixRu",
        },
        { key: "periodStart", label: "Начало периода", width: 160, kind: "date" },
        { key: "periodEnd", label: "Конец периода", width: 160, kind: "date" },
    ];
}

/** The wire field names the producer grid may commit. */
export const MAPPINGS_PRODUCER_EDITABLE_FIELDS = [
    "productId",
    "resellerId",
    "actualProducerId",
    "periodStart",
    "periodEnd",
] as const;

export type ProducerEditableField = (typeof MAPPINGS_PRODUCER_EDITABLE_FIELDS)[number];

/** Fill the server's display fields after a reference edit. */
export function producerDisplayPatch(
    row: Record<string, unknown>,
    field: ProducerEditableField,
    value: string,
    options: Record<"productId" | "resellerId" | "actualProducerId", SelectOption[]>,
): Record<string, unknown> {
    const displayKeys: Record<string, string> = {
        productId: "productName",
        resellerId: "resellerPrefixRu",
        actualProducerId: "actualProducerPrefixRu",
    };
    const displayKey = displayKeys[field];
    if (displayKey === undefined) return {};
    if (!value) return { [displayKey]: "" };
    const option = options[field as "productId" | "resellerId" | "actualProducerId"]?.find(
        (item) => item.value === value,
    );
    return { [displayKey]: option?.label ?? String(row[displayKey] ?? "") };
}
