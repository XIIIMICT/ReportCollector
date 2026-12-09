"use client";

/**
 * Shared DataGrid pre-edit guards: descriptor editability, value normalization
 * (including reference coercion) and the `beforeEdit*` event handlers.
 *
 * Extracted verbatim from `data-grid.tsx`. `afterEdit` (commit + lease release)
 * stays in the component because it calls the module-local translate helpers.
 */
import type { BeforeRangeSaveDataDetails, BeforeSaveDataDetails } from "@revolist/react-datagrid";
import type { MutableRefObject } from "react";

import { checkEdit, checkEditStart, normalizeRangePatch } from "./data-grid-editing";
import type { ColumnDescriptor, GridRow, ReferenceOption, SectionId } from "./grid-config";
import { parseNumericText } from "./grid-edit";
import { groupSkippedCells } from "./skipped-cell-reasons";

export type GridEditGuardsInput = {
    section: SectionId;
    readOnly: boolean;
    keycloakEnabled: boolean;
    descriptorByKey: Map<string, ColumnDescriptor>;
    editableKeys: Set<string>;
    assets: ReferenceOption[];
    deliveryBases: ReferenceOption[];
    rows: GridRow[];
    remoteLocks: ReadonlyMap<string, { fullname: string; email: string }>;
    remotePresence: ReadonlyMap<string, { fullname: string; email: string }>;
    activeLeaseRef: MutableRefObject<string | null>;
    onLockedCellEdit?: ((key: string, ownerName: string) => void) | undefined;
    onAcquireLease?: ((keys: string[]) => void) | undefined;
    onValidationError: (message: string) => void;
    onPasteSkipped?: ((description: string) => void) | undefined;
};

export function useGridEditGuards({
    section,
    readOnly,
    keycloakEnabled,
    descriptorByKey,
    editableKeys,
    assets,
    deliveryBases,
    rows,
    remoteLocks,
    remotePresence,
    activeLeaseRef,
    onLockedCellEdit,
    onAcquireLease,
    onValidationError,
    onPasteSkipped,
}: GridEditGuardsInput) {
    function canEditDescriptor(descriptor: ColumnDescriptor, row: GridRow): boolean {
        return !(
            readOnly ||
            row.__pinnedCopy === true ||
            row.readOnlyRow === true ||
            row.lockedCells?.includes(descriptor.key) ||
            row.isDeleted ||
            descriptor.fixed ||
            descriptor.kind === "calculated" ||
            (descriptor.placeholderOnly === true && row.isPlaceholder !== true) ||
            (keycloakEnabled &&
                (section === "users" || section === "kppkUsers" || section === "logisticsUsers") &&
                !row.isPlaceholder &&
                (descriptor.key === "email" || descriptor.key === "fullname"))
        );
    }

    function canonicalOptions(
        values: unknown[],
        options: ReferenceOption[],
    ): { ok: true; value: string[] } | { ok: false; message: string } {
        const byName = new Map(
            options.map(({ name }) => [name.trim().toLocaleLowerCase("ru-RU"), name.trim()]),
        );
        const result: string[] = [];
        const seen = new Set<string>();
        for (const value of values) {
            const requested = String(value ?? "").trim();
            if (!requested) continue;
            const canonical = byName.get(requested.toLocaleLowerCase("ru-RU"));
            if (!canonical) {
                return { ok: false, message: `значение «${requested}» отсутствует в справочнике.` };
            }
            const key = canonical.toLocaleLowerCase("ru-RU");
            if (!seen.has(key)) {
                seen.add(key);
                result.push(canonical);
            }
        }
        return { ok: true, value: result };
    }

    function normalizeValue(
        value: unknown,
        kind: ColumnDescriptor["kind"],
    ): { ok: true; value: unknown } | { ok: false; message: string } {
        if (kind === "number") {
            if (value === null || value === undefined || String(value).trim() === "") {
                return { ok: true, value: null };
            }
            // parseNumericText accepts any Unicode whitespace as a thousands
            // separator and ',' as the decimal mark (Excel ru-RU buffers).
            const parsed = typeof value === "number" ? value : parseNumericText(value);
            if (parsed === null || !Number.isFinite(parsed) || parsed < 0) {
                return { ok: false, message: "введите конечное неотрицательное число." };
            }
            return { ok: true, value: parsed };
        }
        if (kind === "boolean") {
            if (typeof value === "boolean") return { ok: true, value };
            const normalized = String(value).trim().toLocaleLowerCase("ru-RU");
            if (["да", "true", "1"].includes(normalized)) return { ok: true, value: true };
            if (["нет", "false", "0"].includes(normalized)) return { ok: true, value: false };
            return { ok: false, message: "выберите «Да» или «Нет»." };
        }
        if (kind === "assetsMulti") {
            // Dictionary values contain no commas, so a comma is the separator.
            const requested = Array.isArray(value) ? value : String(value ?? "").split(",");
            const canonical = canonicalOptions(requested, assets);
            if (!canonical.ok) return canonical;
            return { ok: true, value: canonical.value };
        }
        if (kind === "asset" || kind === "basis") {
            if (value === null || value === undefined || String(value).trim() === "") {
                return { ok: true, value: null };
            }
            const canonical = canonicalOptions(
                [String(value)],
                kind === "asset" ? assets : deliveryBases,
            );
            if (!canonical.ok) return canonical;
            return { ok: true, value: canonical.value[0] ?? null };
        }
        if (value === null || value === undefined) return { ok: true, value: null };
        return { ok: true, value: String(value).trim() };
    }

    function beforeEditStart(event: CustomEvent<BeforeSaveDataDetails>) {
        const row = event.detail.model as GridRow;
        const decision = checkEditStart({
            descriptor: descriptorByKey.get(String(event.detail.prop)),
            row,
            editableKeys,
            canEdit: canEditDescriptor,
            remoteLocks,
            remotePresence,
        });
        if (!decision.allowed) {
            event.preventDefault();
            if (decision.owner && decision.canonicalKey) {
                onLockedCellEdit?.(decision.canonicalKey, decision.owner);
            }
            return;
        }
        if (decision.canonicalKey && !row.isPlaceholder) {
            activeLeaseRef.current = decision.canonicalKey;
            onAcquireLease?.([decision.canonicalKey]);
        } else {
            activeLeaseRef.current = null;
        }
    }

    function beforeEdit(event: CustomEvent<BeforeSaveDataDetails>) {
        const decision = checkEdit({
            descriptor: descriptorByKey.get(String(event.detail.prop)),
            row: event.detail.model as GridRow,
            editableKeys,
            canEdit: canEditDescriptor,
            remoteLocks,
            remotePresence,
            activeLease: activeLeaseRef.current,
        });
        if (!decision.allowed) {
            event.preventDefault();
            if (decision.owner && decision.canonicalKey) {
                onLockedCellEdit?.(decision.canonicalKey, decision.owner);
            }
            return;
        }
        const normalized = normalizeValue(event.detail.val, decision.descriptor.kind);
        if (!normalized.ok) {
            event.preventDefault();
            onValidationError(normalized.message);
            return;
        }
        event.detail.val = normalized.value;
    }

    function beforeRangeEdit(event: CustomEvent<BeforeRangeSaveDataDetails>) {
        // Pinned copies are read-only and their coordinates are not rgRow ones.
        if (event.detail.type === "rowPinStart") {
            event.preventDefault();
            return;
        }
        const { skipped, invalid } = normalizeRangePatch({
            patches: event.detail.data as Record<string, GridRow>,
            models: event.detail.models as Record<string, GridRow | undefined>,
            rows,
            descriptors: descriptorByKey,
            editableKeys,
            canEdit: canEditDescriptor,
            remoteLocks,
            remotePresence,
            normalizeValue,
        });
        if (invalid !== null) {
            event.preventDefault();
            onValidationError(invalid);
            return;
        }
        if (skipped.size > 0) {
            const description = groupSkippedCells(skipped);
            onPasteSkipped?.(description);
        }
    }

    return { canEditDescriptor, normalizeValue, beforeEditStart, beforeEdit, beforeRangeEdit };
}
