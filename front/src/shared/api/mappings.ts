import { requestJson, requestWrite } from "@/shared/api/api-error";
import type {
    MappingsAllowedUnitRead,
    MappingsDictionaryReadMappingsNomenclatureRowRead,
    MappingsDictionaryReadMappingsOrgRowRead,
    MappingsDictionaryReadMappingsProductGroupRowRead,
    MappingsDictionaryReadMappingsProductRowRead,
    MappingsDictionaryReadMappingsUomRowRead,
    MappingsUserCreateRequest,
    MappingsUserRowRead,
    MappingsUserUpdateRequest,
    ProductGroupMappingCreateRequest,
    ProductGroupMappingRowRead,
    ProductGroupMappingViewRead,
    ProductProducerMappingCellUpdate,
    ProductProducerMappingCreateRequest,
    ProductProducerMappingRowRead,
    ProductProducerMappingViewRead,
} from "@/shared/api/generated/openapi";
import {
    downloadTableExport,
    tableExportJobFileUrl,
    type ExportJobDescriptor,
} from "@/shared/api/table-export";
import { getCollabSessionId } from "@/shared/collab/ws-client";
import type { ExportColumn } from "@/shared/grid/grid-config";

/**
 * The «Мэппинги» API. The three dictionaries come from the corporate `dict`
 * schema and are read-only (GET only); the main table is collaborative and
 * admin-only on the backend.
 *
 * `source: "fallback"` means the external table is absent and the server
 * returned its built-in demo list — the workspace warns about it.
 */

export type MappingsSectionId = "mappingsProductGroups" | "mappingsUom" | "mappingsOrgs";

export type MappingsDictionary<T> = { source: "external" | "fallback"; rows: T[] };

export type MappingsProductGroupRow =
    MappingsDictionaryReadMappingsProductGroupRowRead["rows"][number];
export type MappingsNomenclatureRow =
    MappingsDictionaryReadMappingsNomenclatureRowRead["rows"][number];
export type MappingsUomRow = MappingsDictionaryReadMappingsUomRowRead["rows"][number];
export type MappingsOrgRow = MappingsDictionaryReadMappingsOrgRowRead["rows"][number];
export type MappingsProductRow = MappingsDictionaryReadMappingsProductRowRead["rows"][number];
export type MappingRow = ProductGroupMappingRowRead;
export type ProducerMappingRow = ProductProducerMappingRowRead;
export type ProducerMappingView = ProductProducerMappingViewRead;
export type ProducerMappingCreatePayload = ProductProducerMappingCreateRequest;
export type ProducerMappingUpdate = ProductProducerMappingCellUpdate;
export type MappingsUser = MappingsUserRowRead;
export type MappingsUserCreatePayload = MappingsUserCreateRequest;
export type MappingsUserUpdatePayload = MappingsUserUpdateRequest;
export type MappingsView = ProductGroupMappingViewRead;
export type MappingCreatePayload = ProductGroupMappingCreateRequest;

export type MappingsUndoResult = {
    applied: boolean;
    reason?: string;
    conflicts?: Array<{ user?: string; field?: string; reason?: string }>;
};

export type MappingsUndoState = { canUndo: boolean; canRedo: boolean };

export async function getMappingsProductGroups(): Promise<
    MappingsDictionary<MappingsProductGroupRow>
> {
    return requestJson("/api/mappings/dictionaries/product-groups");
}

export async function getMappingsNomenclature(): Promise<
    MappingsDictionary<MappingsNomenclatureRow>
> {
    return requestJson("/api/mappings/dictionaries/nomenclature");
}

export async function getMappingsUom(): Promise<MappingsDictionary<MappingsUomRow>> {
    return requestJson("/api/mappings/dictionaries/uom");
}

export async function getMappingsAllowedUnits(): Promise<
    MappingsDictionary<MappingsAllowedUnitRead>
> {
    return requestJson("/api/mappings/dictionaries/allowed-units");
}

export async function getMappingsProducts(): Promise<MappingsDictionary<MappingsProductRow>> {
    return requestJson("/api/mappings/dictionaries/products");
}

export async function getMappingsOrgs(): Promise<MappingsDictionary<MappingsOrgRow>> {
    return requestJson("/api/mappings/dictionaries/orgs");
}

export async function getMappingRows(): Promise<MappingsView> {
    return requestJson("/api/mappings/rows");
}

export async function getProducerMappingRows(): Promise<ProducerMappingView> {
    return requestJson("/api/mappings/producer-rows");
}

export async function createProducerMappingRow(
    payload: ProducerMappingCreatePayload,
): Promise<ProducerMappingRow> {
    return requestWrite(
        `/api/mappings/producer-rows?session_id=${getCollabSessionId()}`,
        "POST",
        payload,
    );
}

export async function updateProducerMappingCell(
    id: string,
    field: string,
    value: unknown,
): Promise<ProducerMappingRow> {
    return requestWrite(
        `/api/mappings/producer-rows/${id}?session_id=${getCollabSessionId()}`,
        "PATCH",
        { field, value },
    );
}

export async function deleteProducerMappingRow(id: string): Promise<void> {
    await requestWrite(
        `/api/mappings/producer-rows/${id}?session_id=${getCollabSessionId()}`,
        "DELETE",
    );
}

export async function getProducerMappingsUndoState(): Promise<MappingsUndoState> {
    return requestJson(
        `/api/mappings/rows/undo-state?session_id=${getCollabSessionId()}&section=mappingsProducers`,
    );
}

export async function undoProducerMappings(skipActionId?: number): Promise<MappingsUndoResult> {
    return requestWrite(`/api/mappings/rows/undo?session_id=${getCollabSessionId()}`, "POST", {
        section: "mappingsProducers",
        skipActionId,
    });
}

export async function redoProducerMappings(skipActionId?: number): Promise<MappingsUndoResult> {
    return requestWrite(`/api/mappings/rows/redo?session_id=${getCollabSessionId()}`, "POST", {
        section: "mappingsProducers",
        skipActionId,
    });
}

export async function createMappingRow(payload: MappingCreatePayload): Promise<MappingRow> {
    return requestWrite(`/api/mappings/rows?session_id=${getCollabSessionId()}`, "POST", payload);
}

export async function updateMappingCell(
    id: string,
    field: string,
    value: unknown,
): Promise<MappingRow> {
    return requestWrite(`/api/mappings/rows/${id}?session_id=${getCollabSessionId()}`, "PATCH", {
        field,
        value,
    });
}

export async function deleteMappingRow(id: string): Promise<void> {
    await requestWrite(`/api/mappings/rows/${id}?session_id=${getCollabSessionId()}`, "DELETE");
}

export type MappingsExportRequest = {
    section: "mappingsRows" | "mappingsProducers" | "mappingsUsers" | MappingsSectionId;
    headerPinned: boolean;
    columns: ExportColumn[];
    /** `null` — «вся таблица»; the visible rows' ids — «видимая». */
    rowIds: string[] | null;
    fileName: string;
    valuesOnly?: boolean;
};

export type MappingsExportJobDownload = {
    job: ExportJobDescriptor;
    fileUrl: string;
    jobsBaseUrl: string;
};

export async function exportMappingsTable(
    request: MappingsExportRequest,
    signal?: AbortSignal,
): Promise<Blob | MappingsExportJobDownload> {
    return downloadTableExport(
        "/api/mappings/export",
        { ...request, valuesOnly: request.valuesOnly ?? true },
        (job, base) => ({ job, fileUrl: tableExportJobFileUrl(base, job.id), jobsBaseUrl: base }),
        signal,
    );
}

export async function getMappingsUndoState(): Promise<MappingsUndoState> {
    return requestJson(`/api/mappings/rows/undo-state?session_id=${getCollabSessionId()}`);
}

export async function undoMappingsRows(skipActionId?: number): Promise<MappingsUndoResult> {
    return requestWrite(`/api/mappings/rows/undo?session_id=${getCollabSessionId()}`, "POST", {
        section: "mappingsRows",
        skipActionId,
    });
}

export async function redoMappingsRows(skipActionId?: number): Promise<MappingsUndoResult> {
    return requestWrite(`/api/mappings/rows/redo?session_id=${getCollabSessionId()}`, "POST", {
        section: "mappingsRows",
        skipActionId,
    });
}

export async function getMappingsUsers(): Promise<MappingsUser[]> {
    return requestJson("/api/mappings/users");
}

export async function createMappingsUser(
    payload: MappingsUserCreatePayload,
): Promise<MappingsUser> {
    return requestWrite(`/api/mappings/users?session_id=${getCollabSessionId()}`, "POST", payload);
}

export async function updateMappingsUser(
    id: string,
    payload: MappingsUserUpdatePayload,
): Promise<MappingsUser> {
    return requestWrite(
        `/api/mappings/users/${id}?session_id=${getCollabSessionId()}`,
        "PATCH",
        payload,
    );
}

export async function deleteMappingsUser(id: string): Promise<void> {
    await requestWrite(`/api/mappings/users/${id}?session_id=${getCollabSessionId()}`, "DELETE");
}

export async function getMappingsUsersUndoState(): Promise<MappingsUndoState> {
    return requestJson(`/api/mappings/users/undo-state?session_id=${getCollabSessionId()}`);
}

export async function undoMappingsUsers(skipActionId?: number): Promise<MappingsUndoResult> {
    return requestWrite(`/api/mappings/users/undo?session_id=${getCollabSessionId()}`, "POST", {
        section: "mappingsUsers",
        skipActionId,
    });
}

export async function redoMappingsUsers(skipActionId?: number): Promise<MappingsUndoResult> {
    return requestWrite(`/api/mappings/users/redo?session_id=${getCollabSessionId()}`, "POST", {
        section: "mappingsUsers",
        skipActionId,
    });
}
