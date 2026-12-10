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

    it("lets the add-row author the route but locks it on saved rows", () => {
        const columns = descriptors();
        const routeKeys = [
            "assetId",
            "productGroupId",
            "originPointId",
            "destinationPointId",
            "transportTypeId",
            "vehicleTypeId",
            "loadingTons",
            "priceKind",
        ];
        for (const key of routeKeys) {
            const column = columns.find((candidate) => candidate.key === key);
            expect(column, key).toBeDefined();
            expect(column?.placeholderOnly, key).toBe(true);
            // A blanket readOnly also locks the trailing add-row, so no rate
            // can ever be created — that was the regression.
            expect(column?.readOnly, key).toBeUndefined();
        }
        for (const key of ["countryFromId", "countryToId"]) {
            expect(columns.find((candidate) => candidate.key === key)?.readOnly, key).toBe(true);
        }
        // Derived reference cells stay fixed on every row, add-row included.
        for (const key of ["dangerous", "etsng", "direction"]) {
            expect(columns.find((candidate) => candidate.key === key)?.fixed, key).toBe(true);
        }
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
