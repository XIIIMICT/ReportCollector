/**
 * Renovation API — plan reads, facets, cell/row edits and lifecycle.
 *
 * Moved verbatim from `renovation.ts` (Phase 4). Runtime request/response shapes
 * are unchanged; `renovation.ts` is now a barrel re-exporting every workflow.
 */

import { requestJson, requestWrite } from "@/shared/api/api-error";
import type { CellUpdate } from "@/shared/api/raw-materials";
import { getCollabSessionId } from "@/shared/collab/ws-client";
import type { FacetSearch } from "@/shared/ui/column-filter-facets";

import type {
    RenovationApprove,
    RenovationColumnFilter,
    RenovationDiff,
    RenovationMeta,
    RenovationPlan,
    RenovationPlanRow,
    RenovationPlanVersion,
    RenovationSortColumn,
    RenovationUpdate,
} from "./renovation-shared";

export type RenovationPlanRows = {
    id: string;
    /** Backend wire values (RPlanState): "pending_approval" is the pending one. */
    state: "working" | "pending_approval" | "archived";
    baselineGeneration: number;
    updatedAt: string;
    updatedBy: string;
    rows: RenovationPlanRow[];
    total: number;
    baselineBoundary: number | null;
    /** Whole-plan row count (ignoring the asset filter) for the «всего» counter. */
    totalAll: number | null;
    /**
     * Rows before the requested `anchorPosition` within the filtered scope —
     * the anchor row's 0-based index (`total` when it is past the last row).
     */
    anchorOffset: number | null;
};

/** Read-only virtual row aggregating a whole plan group. */
export type RenovationAggregateRow = {
    id: string;
    groupKey: string;
    count: number;
    values: Record<string, string | number | boolean>;
};

/** Aggregates are computed over the whole plan, independent of filters. */
export async function getRenovationAggregateRows(
    planId?: string,
): Promise<RenovationAggregateRow[]> {
    const query = planId ? `?plan_id=${encodeURIComponent(planId)}` : "";
    return requestJson(`/api/renovation/plan/aggregate-rows${query}`);
}

/** One page of whole-plan group keys plus the total (cheap, index-only). */
export type RenovationAggregateKeys = {
    keys: string[];
    total: number;
};

export async function getRenovationAggregateKeys(
    planId: string | undefined,
    offset: number,
    limit: number,
): Promise<RenovationAggregateKeys> {
    const params = new URLSearchParams({ offset: String(offset), limit: String(limit) });
    if (planId) params.set("plan_id", planId);
    return requestJson(`/api/renovation/plan/aggregate-keys?${params.toString()}`);
}

/** One branch read of the plan's native remote tree (RevoGrid `tree.remote`). */
export type RenovationTreeQueryInput = {
    planId?: string | undefined;
    asset?: string | null;
    filters?: RenovationColumnFilter[] | null;
    sorting?: RenovationSortColumn[] | null;
    offset: number;
    limit: number;
    parentId?: string | null;
};

export type RenovationTreeRoots = {
    rows: RenovationAggregateRow[];
    total: number;
};

export type RenovationTreeChildren = {
    rows: RenovationPlanRow[];
    total: number;
};

export type RenovationTreeLocation = {
    rootIndex: number;
    childIndex: number;
    groupKey: string | null;
    sourceIndex: number;
};

function treeRequestBody(query: RenovationTreeQueryInput, parentId?: string | null) {
    return {
        parent_id: parentId ?? null,
        offset: query.offset,
        limit: query.limit,
        filters: query.filters ?? [],
        sorting: query.sorting ?? [],
        tz: browserTimeZone(),
    };
}

function treeQueryParams(query: RenovationTreeQueryInput): URLSearchParams {
    const params = new URLSearchParams();
    if (query.planId) params.set("plan_id", query.planId);
    if (query.asset) params.set("asset", query.asset);
    return params;
}

/** Tree roots: one page of virtual aggregate groups plus the group count. */
export async function getRenovationTreeRoots(
    query: RenovationTreeQueryInput,
): Promise<RenovationTreeRoots> {
    return requestWrite(
        `/api/renovation/plan/tree/roots/query?${treeQueryParams(query).toString()}`,
        "POST",
        treeRequestBody(query),
    );
}

/** Tree children: one group's matching detail rows plus their count. */
export async function getRenovationTreeChildren(
    query: RenovationTreeQueryInput,
    parentId: string,
): Promise<RenovationTreeChildren> {
    return requestWrite(
        `/api/renovation/plan/tree/children/query?${treeQueryParams(query).toString()}`,
        "POST",
        treeRequestBody(query, parentId),
    );
}

/** Resolve a plan «№» to the source index of its expanded tree branch. */
export async function locateRenovationTreePosition(
    position: number,
    query: RenovationTreeQueryInput,
): Promise<RenovationTreeLocation | null> {
    const params = treeQueryParams(query);
    params.set("position", String(position));
    return requestWrite(
        `/api/renovation/plan/tree/locate?${params.toString()}`,
        "POST",
        treeRequestBody(query),
    );
}

/** Aggregate values for one chunk of keys (not for the whole plan). */
export async function getRenovationAggregateValues(
    keys: string[],
    planId?: string,
): Promise<RenovationAggregateRow[]> {
    if (keys.length === 0) return [];
    return requestWrite("/api/renovation/plan/aggregate-values", "POST", { keys, plan_id: planId });
}

export async function getRenovationMeta(): Promise<RenovationMeta> {
    return requestJson("/api/renovation/meta");
}

export async function getRenovationPlan(planId?: string): Promise<RenovationPlan> {
    const query = planId ? `?plan_id=${encodeURIComponent(planId)}` : "";
    return requestJson(`/api/renovation/plan${query}`);
}

/** One active header filter: kept display values + the «Пустые» bucket. */
export function browserTimeZone(): string | null {
    if (typeof Intl === "undefined") return null;
    try {
        return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
    } catch {
        return null;
    }
}

export async function getRenovationPlanRows(
    offset: number,
    limit: number,
    planId?: string,
    asset?: string | null,
    filters?: RenovationColumnFilter[] | null,
    sorting?: RenovationSortColumn[] | null,
    positionFrom?: number | null,
    positionTo?: number | null,
    anchorPosition?: number | null,
): Promise<RenovationPlanRows> {
    const params = new URLSearchParams({ offset: String(offset), limit: String(limit) });
    // A `timestamptz` window is typed as LOCAL date and time («15.10.2026
    // 00:00»), exactly what the cells print. Without the zone the server has to
    // read those bounds as UTC, and a filter the user typed would match nothing.
    const zone = browserTimeZone();
    if (planId) params.set("plan_id", planId);
    if (asset) params.set("asset", asset);
    return requestWrite(`/api/renovation/plan/rows/query?${params.toString()}`, "POST", {
        filters: filters ?? [],
        sorting: sorting ?? [],
        tz: zone,
        position_from: positionFrom,
        position_to: positionTo,
        anchor_position: anchorPosition,
    });
}

export async function getRenovationPlanSummary(
    params: {
        planId?: string | undefined;
        asset?: string | null | undefined;
        filters?: RenovationColumnFilter[] | null | undefined;
        positionFrom?: number | null | undefined;
        positionTo?: number | null | undefined;
    } = {},
): Promise<Record<string, number>> {
    const query = new URLSearchParams();
    if (params.planId) query.set("plan_id", params.planId);
    if (params.asset) query.set("asset", params.asset);
    const data = await requestWrite<{ values: Record<string, number> }>(
        `/api/renovation/plan/summary/query?${query.toString()}`,
        "POST",
        {
            filters: params.filters ?? [],
            tz: browserTimeZone(),
            position_from: params.positionFrom,
            position_to: params.positionTo,
        },
    );
    return data.values;
}

export type RenovationFacetValue = {
    value: string | null;
    count: number;
};

export type RenovationFacets = {
    column: string;
    values: RenovationFacetValue[];
    presets?: RenovationFacetValue[];
    totalWithoutSearch?: number | null;
    /** Distinct non-empty values across the whole filtered plan. */
    total: number;
    /** Whether the column has a NULL/empty bucket (the «Пустые» option). */
    hasNulls: boolean;
    /** Total rows represented by all buckets. */
    rowCount?: number;
    /** Missing on older backend workers during a rolling deployment. */
    nullCount?: number;
};

export async function getRenovationPlanFacets(
    column: string,
    params: {
        planId?: string | undefined;
        asset?: string | null | undefined;
        offset?: number | undefined;
        limit?: number | undefined;
        search?: FacetSearch | null | undefined;
        filters?: RenovationColumnFilter[] | undefined;
    } = {},
): Promise<RenovationFacets> {
    const query = new URLSearchParams({ column });
    if (params.planId) query.set("plan_id", params.planId);
    if (params.asset) query.set("asset", params.asset);
    if (params.offset !== undefined) query.set("offset", String(params.offset));
    if (params.limit !== undefined) query.set("limit", String(params.limit));
    const search = params.search;
    return requestWrite(`/api/renovation/plan/facets/query?${query.toString()}`, "POST", {
        filters: params.filters ?? [],
        tz: browserTimeZone(),
        search_kind: search?.kind,
        search_query: search?.kind === "text" ? search.query : undefined,
        search_min: search && search.kind !== "text" ? search.min : undefined,
        search_max: search && search.kind !== "text" ? search.max : undefined,
    });
}

export async function getRenovationPlans(): Promise<RenovationPlanVersion[]> {
    return requestJson("/api/renovation/plans");
}

export async function updateRenovationCells(updates: CellUpdate[]): Promise<RenovationUpdate> {
    return requestWrite(`/api/renovation/plan?session_id=${getCollabSessionId()}`, "PATCH", {
        updates,
    });
}

export async function addRenovationRow(assetId: string): Promise<RenovationPlanRow> {
    return requestWrite("/api/renovation/plan/rows", "POST", { assetId });
}

export async function deleteRenovationRow(rowId: string): Promise<void> {
    return requestWrite(`/api/renovation/plan/rows/${encodeURIComponent(rowId)}`, "DELETE");
}

export async function getRenovationDiff(planId: string): Promise<RenovationDiff> {
    return requestJson(`/api/renovation/plan/diff?plan_id=${encodeURIComponent(planId)}`);
}

export async function submitRenovationPlan(): Promise<RenovationPlanVersion> {
    return requestWrite("/api/renovation/plan/submit", "POST");
}

export async function approveRenovationPlan(): Promise<RenovationApprove> {
    return requestWrite("/api/renovation/plan/approve", "POST");
}
