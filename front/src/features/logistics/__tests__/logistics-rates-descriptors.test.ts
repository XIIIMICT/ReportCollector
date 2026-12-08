import { describe, expect, it } from "bun:test";

import { logisticsRateDescriptors } from "../logistics-rates-descriptors";

function descriptors() {
    return logisticsRateDescriptors({
        assets: [],
        countries: [],
        transportTypes: [],
        productGroups: [{ value: "group-1", label: "Аммиак (001)" }],
        vehicleOptionsForRow: () => [],
        includeAsset: true,
    });
}

describe("logisticsRateDescriptors", () => {
    it("uses a reference column for the nomenclature group with the code in brackets", () => {
        const group = descriptors().find((column) => column.key === "productGroupId");
        expect(group?.label).toBe("Номенклатурная группа");
        expect(group?.kind).toBe("select");
        expect(group?.displayKey).toBe("productGroupName");
        expect(group?.options?.[0]?.label).toBe("Аммиак (001)");
    });

    it("derives «Опасный» and «ЕТСНГ» and drops the retired hazard-class column", () => {
        const keys = descriptors().map((column) => column.key);
        expect(keys).toContain("dangerous");
        expect(keys).toContain("etsng");
        expect(keys).not.toContain("hazardClassValue");
        expect(keys).not.toContain("product");
        expect(descriptors().find((column) => column.key === "etsng")?.calculatedText).toBe(true);
    });
});
