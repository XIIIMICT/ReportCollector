import { describe, expect, it } from "bun:test";

import { logisticsRateDescriptors } from "../logistics-rates-descriptors";

function descriptors() {
    return logisticsRateDescriptors({
        assets: [],
        countries: [],
        transportTypes: [],
        productGroups: [{ value: "group-1", label: "Аммиак (001)" }],
        routePoints: [
            { value: "point-a", label: "Москва, станция (770000)" },
            { value: "point-b", label: "Минск, терминал" },
        ],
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

    it("offers route-point references and never the point chosen for the other end", () => {
        const columns = descriptors();
        const origin = columns.find((column) => column.key === "originPointId");
        const destination = columns.find((column) => column.key === "destinationPointId");
        expect(origin?.label).toBe("Пункт отправления (А)");
        expect(origin?.kind).toBe("select");
        expect(origin?.displayKey).toBe("originPoint");
        expect(destination?.displayKey).toBe("destinationPoint");
        expect(
            origin
                ?.optionsForRow?.({
                    id: "row-1",
                    rowState: "unchanged",
                    changedFields: [],
                    isDeleted: false,
                    destinationPointId: "point-b",
                })
                .map((option) => option.value),
        ).toEqual(["point-a"]);
        expect(
            destination
                ?.optionsForRow?.({
                    id: "row-1",
                    rowState: "unchanged",
                    changedFields: [],
                    isDeleted: false,
                    originPointId: "point-a",
                })
                .map((option) => option.value),
        ).toEqual(["point-b"]);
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
