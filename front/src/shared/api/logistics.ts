import { requestJson, requestWrite } from "@/shared/api/api-error";
import type {
    LogisticsCountryRowRead,
    LogisticsDictionaryReadNomenclatureRowRead,
    LogisticsOrgRowRead,
    LogisticsPriceKind,
    LogisticsProductGroupRowRead,
    LogisticsRatePeriodRead,
    LogisticsRegionRowRead,
    LogisticsRoutePointRowRead,
    LogisticsRateRowRead,
    LogisticsRateViewRead,
    LogisticsTransportRowRead,
    LogisticsUserRowRead,
} from "@/shared/api/generated/openapi";
export type { LogisticsPriceKind } from "@/shared/api/generated/openapi";
import {
    downloadTableExport,
    tableExportJobFileUrl,
    type ExportJobDescriptor,
} from "@/shared/api/table-export";
import { getCollabSessionId } from "@/shared/collab/ws-client";
import type { ExportColumn } from "@/shared/grid/grid-config";

/**
 * The «Логистика» dictionaries. They are read straight from the corporate
 * `dict` schema and are never edited here: the API exposes GET endpoints only.
 *
 * `source` says where the rows came from. `fallback` means the external table
 * is absent and the server returned its built-in demo list — the workspace
 * warns about it instead of presenting the values as real data.
 */

export type LogisticsSectionId =
    | "logisticsProductGroups"
    | "logisticsCountries"
    | "logisticsRegions"
    | "logisticsRoutePoints"
    | "logisticsTransportTypes"
    | "logisticsOrgs";

export type LogisticsSource = "external" | "fallback";

export type LogisticsCountryRow = LogisticsCountryRowRead;
export type LogisticsNomenclatureRow = LogisticsDictionaryReadNomenclatureRowRead["rows"][number];
export type LogisticsTransportRow = LogisticsTransportRowRead;
export type LogisticsRegionRow = LogisticsRegionRowRead;
export type LogisticsRoutePointRow = LogisticsRoutePointRowRead;
export type LogisticsOrgRow = LogisticsOrgRowRead;
export type LogisticsProductGroupRow = LogisticsProductGroupRowRead;
export type LogisticsRatePeriod = LogisticsRatePeriodRead;
export type LogisticsRole = LogisticsUserRowRead["role"];
export type LogisticsUserRow = LogisticsUserRowRead;

export type LogisticsUserCreatePayload = {
    email: string;
    fullname: string | null;
    role: LogisticsRole;
    assetIds: string[];
};

/** One «Ставка» row; the computed fields arrive ready to display. */
export type LogisticsRateRow = LogisticsRateRowRead;
export type LogisticsRateView = LogisticsRateViewRead;

/** Create a route with its initial period costs. */
export type LogisticsRateCreatePayload = {
    periodDate: string;
    /** A single granted asset may be inferred by the server. */
    assetId: string | null;
    productGroupId: string | null;
    originPointId: string | null;
    destinationPointId: string | null;
    transportTypeId: string;
    vehicleTypeId: string | null;
    loadingTons: number;
    priceKind: LogisticsPriceKind;
    freightRateRub?: number | null;
    freightRateUsd?: number | null;
    pprRateRub?: number | null;
    pprRateUsd?: number | null;
    deliveryRateRub?: number | null;
    deliveryRateUsd?: number | null;
    note?: string | null;
};

export type LogisticsUndoResult = {
    applied: boolean;
    reason?: string;
    conflicts?: Array<{ user?: string; field?: string; reason?: string }>;
};

export type LogisticsUndoState = {
    canUndo: boolean;
    canRedo: boolean;
};

export type LogisticsDictionary<T> = {
    source: LogisticsSource;
    rows: T[];
};

export async function getLogisticsAssetGrants(): Promise<string[]> {
    return requestJson("/api/logistics/asset-grants");
}

export async function getLogisticsNomenclature(): Promise<
    LogisticsDictionary<LogisticsNomenclatureRow>
> {
    return requestJson("/api/logistics/dictionaries/nomenclature");
}

export async function getLogisticsCountries(): Promise<LogisticsDictionary<LogisticsCountryRow>> {
    return requestJson("/api/logistics/dictionaries/countries");
}

export async function getLogisticsRegions(): Promise<LogisticsDictionary<LogisticsRegionRow>> {
    return requestJson("/api/logistics/dictionaries/regions");
}

/** The route-point options of the «Пункт А/Б» rate columns. */
export async function getLogisticsRoutePoints(): Promise<
    LogisticsDictionary<LogisticsRoutePointRow>
> {
    return requestJson("/api/logistics/dictionaries/routepoints");
}

export async function getLogisticsTransportTypes(): Promise<
    LogisticsDictionary<LogisticsTransportRow>
> {
    return requestJson("/api/logistics/dictionaries/transport-types");
}

export async function getLogisticsOrgs(): Promise<LogisticsDictionary<LogisticsOrgRow>> {
    return requestJson("/api/logistics/dictionaries/orgs");
}

/** The product-group options of the «Номенклатурная группа» rate column. */
export async function getLogisticsProductGroups(): Promise<
    LogisticsDictionary<LogisticsProductGroupRow>
> {
    return requestJson("/api/logistics/dictionaries/product-groups");
}

export async function getLogisticsUsers(): Promise<LogisticsUserRow[]> {
    return requestJson("/api/logistics/users");
}

export async function createLogisticsUser(
    payload: LogisticsUserCreatePayload,
): Promise<LogisticsUserRow> {
    return requestWrite(`/api/logistics/users?session_id=${getCollabSessionId()}`, "POST", payload);
}

export async function updateLogisticsUserCell(
    id: string,
    field: string,
    value: unknown,
): Promise<LogisticsUserRow> {
    return requestWrite(`/api/logistics/users/${id}?session_id=${getCollabSessionId()}`, "PATCH", {
        [field]: value,
    });
}

export async function deleteLogisticsUser(id: string): Promise<void> {
    await requestWrite(`/api/logistics/users/${id}?session_id=${getCollabSessionId()}`, "DELETE");
}

export async function getLogisticsUsersUndoState(): Promise<LogisticsUndoState> {
    return requestJson(`/api/logistics/users/undo-state?session_id=${getCollabSessionId()}`);
}

export async function undoLogisticsUsers(skipActionId?: number): Promise<LogisticsUndoResult> {
    return requestWrite(`/api/logistics/users/undo?session_id=${getCollabSessionId()}`, "POST", {
        section: "logisticsUsers",
        skipActionId,
    });
}

export async function redoLogisticsUsers(skipActionId?: number): Promise<LogisticsUndoResult> {
    return requestWrite(`/api/logistics/users/redo?session_id=${getCollabSessionId()}`, "POST", {
        section: "logisticsUsers",
        skipActionId,
    });
}

/** Months with a USD rate — the only periods the toolbar offers. */
export async function getLogisticsRatePeriods(): Promise<LogisticsRatePeriod[]> {
    return requestJson("/api/logistics/rates/periods");
}

export async function getLogisticsRates(month: number, year: number): Promise<LogisticsRateView> {
    return requestJson(`/api/logistics/rates?month=${month}&year=${year}`);
}

export async function createLogisticsRate(
    payload: LogisticsRateCreatePayload,
): Promise<LogisticsRateRow> {
    return requestWrite(`/api/logistics/rates?session_id=${getCollabSessionId()}`, "POST", payload);
}

export async function updateLogisticsRateCell(
    id: string,
    periodDate: string,
    field: string,
    value: unknown,
): Promise<LogisticsRateRow> {
    return requestWrite(`/api/logistics/rates/${id}?session_id=${getCollabSessionId()}`, "PATCH", {
        periodDate,
        field,
        value,
    });
}

export async function updateLogisticsRateBatch(
    periodDate: string,
    updates: Array<{ rowId: string; field: string; value: unknown }>,
): Promise<LogisticsRateRow[]> {
    return requestWrite(`/api/logistics/rates/batch?session_id=${getCollabSessionId()}`, "PATCH", {
        periodDate,
        updates,
    });
}

export async function deleteLogisticsRate(id: string): Promise<void> {
    await requestWrite(`/api/logistics/rates/${id}?session_id=${getCollabSessionId()}`, "DELETE");
}

export type LogisticsExportSection =
    | "logisticsRates"
    | "logisticsProductGroups"
    | "logisticsCountries"
    | "logisticsRegions"
    | "logisticsRoutePoints"
    | "logisticsTransportTypes"
    | "logisticsOrgs"
    | "logisticsUsers";

export type LogisticsExportRequest = {
    section: LogisticsExportSection;
    headerPinned: boolean;
    columns: ExportColumn[];
    /** `null` — «вся таблица»; the visible rows' ids — «видимая». */
    rowIds: string[] | null;
    fileName: string;
    valuesOnly?: boolean;
    /** Required for «Ставки»: the grid shows one month/year. */
    month?: number | null;
    year?: number | null;
    start?: string | null;
    end?: string | null;
};

/** Download a «Логистика» grid as XLSX (inline or a durable job). */
export type LogisticsExportJobDownload = {
    job: ExportJobDescriptor;
    fileUrl: string;
    jobsBaseUrl: string;
};

export async function exportLogisticsTable(
    request: LogisticsExportRequest,
    signal?: AbortSignal,
): Promise<Blob | LogisticsExportJobDownload> {
    return downloadTableExport(
        "/api/logistics/export",
        { ...request, valuesOnly: request.valuesOnly ?? true },
        (job, base) => ({ job, fileUrl: tableExportJobFileUrl(base, job.id), jobsBaseUrl: base }),
        signal,
    );
}

export async function getLogisticsRatesUndoState(periodDate: string): Promise<LogisticsUndoState> {
    return requestJson(
        `/api/logistics/rates/undo-state?session_id=${getCollabSessionId()}&period_date=${periodDate}`,
    );
}

export async function undoLogisticsRates(
    periodDate: string,
    skipActionId?: number,
): Promise<LogisticsUndoResult> {
    return requestWrite(`/api/logistics/rates/undo?session_id=${getCollabSessionId()}`, "POST", {
        section: "logisticsRates",
        reportMonth: periodDate,
        skipActionId,
    });
}

export async function redoLogisticsRates(
    periodDate: string,
    skipActionId?: number,
): Promise<LogisticsUndoResult> {
    return requestWrite(`/api/logistics/rates/redo?session_id=${getCollabSessionId()}`, "POST", {
        section: "logisticsRates",
        reportMonth: periodDate,
        skipActionId,
    });
}
