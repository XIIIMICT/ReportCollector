"use client";

import { toast } from "@heroui/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { logisticsRateDescriptors } from "@/features/logistics/logistics-rates-descriptors";
import {
    rateDirectionPreview,
    rateNetRub,
    rateNetUsd,
    ratePair,
    rateRub,
    rateUsd,
} from "@/features/logistics/logistics-rates-rules";
import {
    createLogisticsRate,
    deleteLogisticsRate,
    exportLogisticsTable,
    getLogisticsCountries,
    getLogisticsOrgs,
    getLogisticsProductGroups,
    getLogisticsRates,
    getLogisticsRoutePoints,
    getLogisticsRatesUndoState,
    getLogisticsTransportTypes,
    redoLogisticsRates,
    undoLogisticsRates,
    updateLogisticsRateCell,
    type LogisticsCountryRow,
    type LogisticsOrgRow,
    type LogisticsProductGroupRow,
    type LogisticsPriceKind,
    type LogisticsRateCreatePayload,
    type LogisticsRateRow,
    type LogisticsRole,
    type LogisticsRoutePointRow,
    type LogisticsTransportRow,
} from "@/shared/api/logistics";
import type { CellUpdate } from "@/shared/api/raw-materials";
import {
    applyRevisionedRemoteCell,
    type RevisionedRemoteCell,
} from "@/shared/collab/revisioned-remote-cells";
import { useCollabRoom, type CollabRoom } from "@/shared/collab/use-collab-room";
import { useRemoteCellMaps } from "@/shared/collab/use-remote-cell-maps";
import type { CollabCellChanged } from "@/shared/collab/ws-client";
import { DataGrid, type DataGridHandle } from "@/shared/grid/data-grid";
import { draftRowScope, useDraftRowState } from "@/shared/grid/draft-row-store";
import {
    exportFileName,
    type GridRow,
    type ReferenceOption,
    type SelectOption,
} from "@/shared/grid/grid-config";
import { buildGridResetState } from "@/shared/grid/grid-reset-state";
import type { GridViewStats } from "@/shared/grid/grid-types";
import { useGridColumnFilters } from "@/shared/grid/use-grid-column-filters";
import { useAsyncData } from "@/shared/hooks/use-async-data";
import { useScopedAsyncData } from "@/shared/hooks/use-scoped-async-data";
import { DeleteRecordDialog, NO_ROW_SELECTED_REASON } from "@/shared/ui/action-items";
import { GridErrorBoundary } from "@/shared/ui/grid-error-boundary";
import { GridLoadingSkeleton } from "@/shared/ui/grid-loading-skeleton";
import { gridWarningHandlers } from "@/shared/ui/grid-warnings";
import {
    errorMessage,
    publishSelection,
    toGridRow,
    type ClipboardActions,
} from "@/shared/ui/text-helpers";
import { useGridClipboardActions } from "@/shared/ui/use-grid-clipboard-actions";
import { useTableExport, type ExportMode } from "@/shared/ui/use-table-export";
import type { FillDirection } from "@/shared/ui/use-view-state";
import { GridLoadError, ScopeStaleNotice } from "@/shared/ui/workspace-feedback";

const gridWarnings = gridWarningHandlers({ lockedVerb: "редактирует" });
const NO_REFERENCES: ReferenceOption[] = [];
const NEW_RATE_ID = "new-rate";
const DEFAULT_USD_RATE = 83.9;
/** Each pair stores both currencies; the typed one decides the derivation. */
const RATE_PAIRS = [
    ["freightRateRub", "freightRateUsd"],
    ["pprRateRub", "pprRateUsd"],
    ["deliveryRateRub", "deliveryRateUsd"],
] as const;

/**
 * Editable cells: the cost half only. The route is one global record whose
 * fields are read-only in every period; the server keeps the same closed list
 * for undo/leases.
 */
const RATE_EDITABLE_FIELDS = [
    "freightRateRub",
    "freightRateUsd",
    "pprRateRub",
    "pprRateUsd",
    "deliveryRateRub",
    "deliveryRateUsd",
    "note",
] as const;
const CANONICAL_TABLE = "l_delivery_routes";

type RateDraft = {
    assetId: string;
    assetName: string;
    productGroupId: string;
    productGroupName: string;
    etsng: string;
    direction: string;
    countryFromId: string;
    countryFromName: string;
    originPointId: string;
    originPoint: string;
    countryToId: string;
    countryToName: string;
    destinationPointId: string;
    destinationPoint: string;
    transportTypeId: string;
    transportTypeName: string;
    vehicleTypeId: string;
    vehicleTypeName: string;
    // The draft starts empty: a new rate must be typed explicitly, never
    // silently created with 0,00 in every rate cell.
    loadingTons: number | null;
    freightRateRub: number | null;
    freightRateUsd: number | null;
    pprRateRub: number | null;
    pprRateUsd: number | null;
    deliveryRateRub: number | null;
    deliveryRateUsd: number | null;
    netRateRub: number;
    netRateUsd: number;
    // Empty until the user picks one: «Индикатив» is no longer preselected.
    priceKind: LogisticsPriceKind | "";
    note: string;
    dangerous: boolean;
    // The draft has no history, so the deviations stay empty.
    deviationRub: null;
    deviationUsd: null;
    deviationPercent: null;
};

function emptyDraft(): RateDraft {
    return {
        assetId: "",
        assetName: "",
        productGroupId: "",
        productGroupName: "",
        etsng: "",
        direction: "",
        countryFromId: "",
        countryFromName: "",
        originPointId: "",
        originPoint: "",
        countryToId: "",
        countryToName: "",
        destinationPointId: "",
        destinationPoint: "",
        transportTypeId: "",
        transportTypeName: "",
        vehicleTypeId: "",
        vehicleTypeName: "",
        loadingTons: null,
        freightRateRub: null,
        freightRateUsd: null,
        pprRateRub: null,
        pprRateUsd: null,
        deliveryRateRub: null,
        deliveryRateUsd: null,
        netRateRub: 0,
        netRateUsd: 0,
        priceKind: "",
        note: "",
        dangerous: false,
        deviationRub: null,
        deviationUsd: null,
        deviationPercent: null,
    };
}

/** The three rate cells derived from the chosen `dict.product_groups` row. */
function productGroupPreview(
    id: string,
    groups: readonly LogisticsProductGroupRow[],
): Pick<RateDraft, "productGroupName" | "dangerous" | "etsng"> {
    const group = groups.find((item) => item.id === id);
    if (group === undefined) {
        return { productGroupName: "", dangerous: false, etsng: "" };
    }
    return {
        productGroupName: `${group.name} (${group.code})`,
        dangerous: group.isHazardous ?? false,
        etsng: group.tariffNomenclature ?? "",
    };
}

/** «name (code)», or just the name when the corporate code is empty. */
function routePointLabel(id: string, points: readonly LogisticsRoutePointRow[]): string {
    const point = points.find((item) => item.id === id);
    if (point === undefined) return "";
    return point.code ? `${point.name} (${point.code})` : point.name;
}

type RateDeriveContext = {
    orgOptions: SelectOption[];
    countryOptions: SelectOption[];
    countryById: Map<string, LogisticsCountryRow>;
    productGroupRows: readonly LogisticsProductGroupRow[];
    transportLabelById: Map<string, string>;
    vehicleOptionsByType: Map<string, SelectOption[]>;
    usdRate: number;
    /** The last cell the remote room delivered for the row, if any. */
    changedField?: string | undefined;
};

/**
 * Re-derive the cells the server computes after a REMOTE edit.
 *
 * The room carries only the cell that changed: a reference edit arrives without
 * its label (`displayKey` still renders the old name) and a product-group/rub/
 * transport edit without the values derived from it — «Опасный», «ЕТСНГ»,
 * «Направление», the dollar equivalents and the cleared vehicle type. Local
 * recomputation keeps the form
 * consistent without refetching the whole period while the user is typing.
 */
function derivedRatePatch(row: GridRow, ctx: RateDeriveContext): Partial<GridRow> {
    const patch: Partial<GridRow> = {};
    const assetId = String(row.assetId ?? "");
    const asset = ctx.orgOptions.find((option) => option.value === assetId);
    if (asset) patch.assetName = asset.label;
    const fromId = String(row.countryFromId ?? "");
    const toId = String(row.countryToId ?? "");
    const countryFrom = ctx.countryOptions.find((option) => option.value === fromId);
    const countryTo = ctx.countryOptions.find((option) => option.value === toId);
    if (countryFrom) patch.countryFromName = countryFrom.label;
    if (countryTo) patch.countryToName = countryTo.label;
    // Clearing both references clears the computed direction too — otherwise
    // the cell keeps the value derived from the countries that are gone.
    patch.direction = rateDirectionPreview(
        fromId,
        toId,
        (countryId) => ctx.countryById.get(countryId)?.market,
    );
    const transportId = String(row.transportTypeId ?? "");
    const transport = ctx.transportLabelById.get(transportId);
    if (transport !== undefined) patch.transportTypeName = transport;
    const allowedVehicles = ctx.vehicleOptionsByType.get(transportId) ?? [];
    const vehicleId = String(row.vehicleTypeId ?? "");
    const vehicle = allowedVehicles.find((option) => option.value === vehicleId);
    if (vehicle !== undefined) {
        patch.vehicleTypeName = vehicle.label;
    } else if (vehicleId !== "" && transport !== undefined) {
        // The server clears a vehicle type the new transport type no longer
        // allows. Only when the transport is one of the loaded ones — a
        // dictionary row deleted after the rate referenced it is NOT a reason
        // to wipe the vehicle, and its label stays as the server sent it.
        patch.vehicleTypeId = null;
        patch.vehicleTypeName = "";
    }
    // The group is the single source of «Опасный» and «ЕТСНГ»; neither is
    // stored on the rate, so a remote group edit must update both locally.
    Object.assign(
        patch,
        productGroupPreview(String(row.productGroupId ?? ""), ctx.productGroupRows),
    );
    // One currency per pair is authoritative: the one the remote edit carried.
    // The other arrives stale in the local row and must be re-derived from it.
    for (const [rubField, usdField] of RATE_PAIRS) {
        const rub = row[rubField];
        const usd = row[usdField];
        if (rub === null && usd === null) {
            patch[rubField] = null;
            patch[usdField] = null;
            continue;
        }
        const entered = ctx.changedField === usdField ? "usd" : "rub";
        const pair = ratePair(Number(rub ?? 0), Number(usd ?? 0), ctx.usdRate, entered);
        patch[rubField] = pair.rub;
        patch[usdField] = pair.usd;
    }
    const rubOf = (field: (typeof RATE_PAIRS)[number][0]) =>
        Number(patch[field] ?? row[field] ?? 0);
    const usdOf = (field: (typeof RATE_PAIRS)[number][1]) =>
        Number(patch[field] ?? row[field] ?? 0);
    patch.netRateRub = rateNetRub(
        rubOf("freightRateRub"),
        rubOf("pprRateRub"),
        rubOf("deliveryRateRub"),
    );
    patch.netRateUsd = rateNetUsd(
        usdOf("freightRateUsd"),
        usdOf("pprRateUsd"),
        usdOf("deliveryRateUsd"),
    );
    // The deviations ride on the previous month's net rates, which the row
    // read carries; without a previous row the server sent null and the
    // cells keep their (empty) server values.
    if (row.prevNetRateRub !== null && row.prevNetRateRub !== undefined) {
        patch.deviationRub =
            Math.round((Number(patch.netRateRub) - Number(row.prevNetRateRub)) * 100) / 100;
        patch.deviationUsd =
            Math.round((Number(patch.netRateUsd) - Number(row.prevNetRateUsd)) * 100) / 100;
        // «%» is temporarily the same rub difference (the division arrives
        // with the real percentage formula).
        patch.deviationPercent = patch.deviationRub;
    }
    return patch;
}

function draftRow(draft: RateDraft): GridRow {
    return {
        ...draft,
        id: NEW_RATE_ID,
        rowState: "new",
        changedFields: [],
        isDeleted: false,
        isPlaceholder: true,
        // The draft previews the cells the server computes (direction, net,
        // deviations) with the green tint. The six rate cells are editable now.
        highlightCalculatedInPlaceholder: true,
        // The vehicle type is a dependent field: without a transport type there
        // is nothing to choose from, so the cell stays read-only (and explains
        // itself on hover) instead of opening an empty popover.
        ...(draft.transportTypeId ? {} : { lockedCells: ["vehicleTypeId"] }),
    };
}

/** Lock the dependent cells of a row (the vehicle needs a transport type). */
function applyRowLocks(row: GridRow): GridRow {
    if (String(row.transportTypeId ?? "") === "") row.lockedCells = ["vehicleTypeId"];
    else delete row.lockedCells;
    return row;
}

/**
 * The «Ставки» main form.
 *
 * The table is period-scoped: the month/year selects in the toolbar choose the
 * rows (and the period a new row is inserted with). The trailing empty row is a
 * local draft: it accumulates edits and the server inserts the record only when
 * every required field is filled. An incomplete draft survives a period switch.
 * Collaboration, leases and undo/redo follow the КППК pattern; the computed
 * direction/dollar/deviation columns are never stored.
 */
export function LogisticsRatesSection({
    month,
    year,
    role,
    headerPinned,
    rowHeight,
    fillDirection,
    showServiceColumns,
    onServiceColumnsChange,
    onGridStatsChange,
    onSelectionLabelChange,
    onSelectionDetailChange,
    onClipboardStateChange,
    onResetState,
    onUndoStateChange,
    onDeleteState,
    onExportState,
    onUsdRateChange,
    onRoomChange,
}: {
    month: number;
    year: number;
    /** The current user's «Логистика» role: admin, reviewer or asset worker. */
    role: LogisticsRole;
    headerPinned: boolean;
    rowHeight: number;
    fillDirection?: FillDirection | undefined;
    showServiceColumns: boolean;
    onServiceColumnsChange: (visible: boolean) => void;
    onGridStatsChange: (stats: GridViewStats) => void;
    onSelectionLabelChange: (label: string | null) => void;
    onSelectionDetailChange: (detail: string | null) => void;
    onClipboardStateChange: (state: ClipboardActions) => void;
    onResetState: (state: {
        resetColumnWidths: () => void;
        resetFiltersSorting: () => void;
    }) => void;
    onUndoStateChange: (state: {
        canUndo: boolean;
        canRedo: boolean;
        onUndo: () => void;
        onRedo: () => void;
    }) => void;
    onDeleteState: (state: {
        canDelete: boolean;
        blockedReason: string | null;
        onDelete: () => void;
    }) => void;
    onExportState: (state: {
        pending: boolean;
        rowCount: number;
        onExport: (mode: ExportMode, valuesOnly?: boolean) => void;
        cancel?: (() => void) | undefined;
    }) => void;
    onUsdRateChange: (rate: number | null) => void;
    onRoomChange: (room: CollabRoom | null) => void;
}) {
    const periodDate = `${year}-${String(month).padStart(2, "0")}-01`;
    // A reviewer only reads; an asset worker writes within the server's scope.
    const canEdit = role === "admin" || role === "asset_worker";
    const isAdminRole = role === "admin";
    const gridRef = useRef<DataGridHandle>(null);
    const [reloadKey, setReloadKey] = useState(0);
    // The rates draft deliberately has no month/year in its scope: it already
    // survived a period switch before the shared draft store existed.
    const [draft, setDraft] = useDraftRowState<RateDraft>(
        draftRowScope("logistics", "logisticsRates"),
        emptyDraft,
    );
    const [deleteOpen, setDeleteOpen] = useState(false);
    const [selectedRowIds, setSelectedRowIds] = useState<string[]>([]);
    const [isMutationPending, setIsMutationPending] = useState(false);
    const createPendingRef = useRef(false);
    const pendingCommitRef = useRef<Promise<boolean> | null>(null);
    const readStartedAtRef = useRef<number | null>(null);
    const [remoteCellValues, setRemoteCellValues] = useState<Map<string, RevisionedRemoteCell>>(
        new Map(),
    );
    const [undoState, setUndoState] = useState({ canUndo: false, canRedo: false });
    const { filters, setFilters, clearFilters } = useGridColumnFilters(
        "logistics",
        "logisticsRates",
    );

    const loader = useCallback(() => {
        readStartedAtRef.current = Date.now();
        return getLogisticsRates(month, year);
    }, [month, year]);
    const { data, error, loading, loadedScope } = useScopedAsyncData(periodDate, loader, [
        loader,
        periodDate,
        reloadKey,
    ]);
    const refresh = useCallback(() => setReloadKey((key) => key + 1), []);
    useEffect(() => {
        // The toolbar prints the rate the SERVER returned; nothing is shown
        // while the period loads (the constant default would be a guess).
        onUsdRateChange(data?.usdRate ?? null);
        return () => onUsdRateChange(null);
    }, [data, onUsdRateChange]);
    const { data: orgs } = useAsyncData(() => getLogisticsOrgs(), []);
    const { data: countries } = useAsyncData(() => getLogisticsCountries(), []);
    const { data: transport } = useAsyncData(() => getLogisticsTransportTypes(), []);
    const { data: productGroups } = useAsyncData(() => getLogisticsProductGroups(), []);
    const { data: routePoints } = useAsyncData(() => getLogisticsRoutePoints(), []);

    const orgRows = orgs?.rows ?? [];
    const countryRows = countries?.rows ?? [];
    const transportRows = transport?.rows ?? [];
    const productGroupRows = productGroups?.rows ?? [];
    const routePointRows = routePoints?.rows ?? [];
    const usdRate = data?.usdRate ?? DEFAULT_USD_RATE;
    const scopeStale = loading || loadedScope !== periodDate;

    const orgOptions = useMemo<SelectOption[]>(
        () => orgRows.map((row: LogisticsOrgRow) => ({ value: row.id, label: row.prefixRu })),
        [orgRows],
    );
    const countryOptions = useMemo<SelectOption[]>(
        () =>
            countryRows.map((row: LogisticsCountryRow) => ({
                value: row.id,
                label: row.shortname,
            })),
        [countryRows],
    );
    const transportOptions = useMemo<SelectOption[]>(() => {
        const seen = new Set<string>();
        const result: SelectOption[] = [];
        for (const row of transportRows as LogisticsTransportRow[]) {
            if (seen.has(row.transportTypeId)) continue;
            seen.add(row.transportTypeId);
            result.push({ value: row.transportTypeId, label: row.transportType });
        }
        return result;
    }, [transportRows]);
    const vehicleOptionsByType = useMemo(() => {
        const result = new Map<string, SelectOption[]>();
        for (const row of transportRows as LogisticsTransportRow[]) {
            if (row.vehicleTypeId === null || row.vehicleType === "") continue;
            const options = result.get(row.transportTypeId) ?? [];
            options.push({ value: row.vehicleTypeId, label: row.vehicleType });
            result.set(row.transportTypeId, options);
        }
        return result;
    }, [transportRows]);
    const productGroupOptions = useMemo<SelectOption[]>(
        () =>
            productGroupRows.map((row: LogisticsProductGroupRow) => ({
                value: row.id,
                label: `${row.name} (${row.code})`,
            })),
        [productGroupRows],
    );
    const routePointOptions = useMemo<SelectOption[]>(
        () =>
            routePointRows.map((row: LogisticsRoutePointRow) => ({
                value: row.id,
                label: row.code ? `${row.name} (${row.code})` : row.name,
            })),
        [routePointRows],
    );
    const countryById = useMemo(
        () => new Map(countryRows.map((row) => [row.id, row])),
        [countryRows],
    );
    const transportLabelById = useMemo(
        () => new Map(transportOptions.map((option) => [option.value, option.label])),
        [transportOptions],
    );
    const vehicleOptionsForRow = useCallback(
        (row: GridRow): SelectOption[] =>
            vehicleOptionsByType.get(String(row.transportTypeId ?? "")) ?? [],
        [vehicleOptionsByType],
    );
    const columnDescriptors = useMemo(
        () =>
            logisticsRateDescriptors({
                assets: orgOptions,
                countries: countryOptions,
                transportTypes: transportOptions,
                productGroups: productGroupOptions,
                routePoints: routePointOptions,
                vehicleOptionsForRow,
                includeAsset: role !== "asset_worker",
            }),
        [
            orgOptions,
            countryOptions,
            transportOptions,
            productGroupOptions,
            routePointOptions,
            vehicleOptionsForRow,
            role,
        ],
    );

    const selfCellHandlerRef = useRef<(event: CollabCellChanged) => void>(() => {});
    const room = useCollabRoom({
        projectKey: "logistics",
        section: "logisticsRates",
        reportMonth: periodDate,
        enabled: canEdit,
        onCellChanged: (event) => selfCellHandlerRef.current(event),
        onRowsChanged: refresh,
        onReconnect: () => {
            setRemoteCellValues(new Map());
            refresh();
        },
    });
    selfCellHandlerRef.current = (event) => {
        if (event.section !== "logisticsRates") return;
        const key = `${CANONICAL_TABLE}/${event.rowId}/${event.field}`;
        setRemoteCellValues((current) =>
            applyRevisionedRemoteCell(current, key, event, readStartedAtRef.current),
        );
    };
    const { remoteLocks, remotePresence, remoteCellInfo } = useRemoteCellMaps(room);

    useEffect(() => {
        onRoomChange(room);
        return () => onRoomChange(null);
    }, [onRoomChange, room]);

    useEffect(() => {
        setRemoteCellValues(new Map());
    }, [periodDate]);

    const refreshUndoState = useCallback(async () => {
        try {
            setUndoState(await getLogisticsRatesUndoState(periodDate));
        } catch {
            setUndoState({ canUndo: false, canRedo: false });
        }
    }, [periodDate]);

    useEffect(() => {
        void refreshUndoState();
    }, [refreshUndoState]);

    const runUndo = useCallback(async () => {
        try {
            // An edit that has not landed yet must reach the server first: undo
            // walks the journal, and a late PATCH would re-add the action behind it.
            if (pendingCommitRef.current) await pendingCommitRef.current;
            const result = await undoLogisticsRates(periodDate);
            if (!result.applied) {
                toast.danger("Не удалось отменить", {
                    description: result.conflicts?.[0]?.user || "Действие недоступно.",
                });
            }
            refresh();
        } catch (reason) {
            toast.danger("Не удалось отменить", { description: errorMessage(reason) });
        } finally {
            void refreshUndoState();
        }
    }, [periodDate, refresh, refreshUndoState]);

    const runRedo = useCallback(async () => {
        try {
            if (pendingCommitRef.current) await pendingCommitRef.current;
            const result = await redoLogisticsRates(periodDate);
            if (!result.applied) {
                toast.danger("Не удалось повторить", {
                    description: result.conflicts?.[0]?.user || "Действие недоступно.",
                });
            }
            refresh();
        } catch (reason) {
            toast.danger("Не удалось повторить", { description: errorMessage(reason) });
        } finally {
            void refreshUndoState();
        }
    }, [periodDate, refresh, refreshUndoState]);

    useEffect(() => {
        onUndoStateChange({
            canUndo: undoState.canUndo,
            canRedo: undoState.canRedo,
            onUndo: () => void runUndo(),
            onRedo: () => void runRedo(),
        });
    }, [onUndoStateChange, runRedo, runUndo, undoState.canRedo, undoState.canUndo]);

    const existingRows = useMemo(() => {
        const rows = data?.rows ?? [];
        const derive: RateDeriveContext = {
            orgOptions,
            countryOptions,
            countryById,
            productGroupRows,
            transportLabelById,
            vehicleOptionsByType,
            usdRate,
        };
        return rows.map((row: LogisticsRateRow) => {
            const gridRow = toGridRow(row);
            if (room) {
                gridRow.canonicalCells = {};
                let remoteApplied = false;
                let changedField: string | undefined;
                for (const field of RATE_EDITABLE_FIELDS) {
                    const key = `${CANONICAL_TABLE}/${row.id}/${field}`;
                    gridRow.canonicalCells[field] = key;
                    const remote = remoteCellValues.get(key);
                    if (remote !== undefined) {
                        gridRow[field] = remote.value;
                        remoteApplied = true;
                        changedField = field;
                    }
                }
                // A remote edit delivers only the changed cell — its labels and
                // the cells computed from it must be re-derived locally.
                if (remoteApplied) {
                    Object.assign(gridRow, derivedRatePatch(gridRow, { ...derive, changedField }));
                }
            }
            // A dependent cell locks when its trigger is still empty (the
            // transport type may arrive remotely, so this is computed last).
            return applyRowLocks(gridRow);
        });
    }, [
        countryById,
        countryOptions,
        data,
        orgOptions,
        productGroupRows,
        remoteCellValues,
        room,
        transportLabelById,
        usdRate,
        vehicleOptionsByType,
    ]);
    const gridRows = useMemo(
        () => (canEdit ? [...existingRows, draftRow(draft)] : existingRows),
        [canEdit, draft, existingRows],
    );

    const applyDraftPatch = useCallback(
        (patch: Record<string, unknown>) => {
            setDraft((current) => {
                const next = { ...current, ...patch } as RateDraft;
                if ("assetId" in patch) {
                    next.assetName =
                        orgOptions.find((option) => option.value === String(patch.assetId))
                            ?.label ?? "";
                }
                if ("countryFromId" in patch) {
                    next.countryFromName =
                        countryOptions.find(
                            (option) => option.value === String(patch.countryFromId),
                        )?.label ?? "";
                }
                if ("countryToId" in patch) {
                    next.countryToName =
                        countryOptions.find((option) => option.value === String(patch.countryToId))
                            ?.label ?? "";
                }
                if ("originPointId" in patch) {
                    next.originPointId = String(patch.originPointId ?? "");
                    next.originPoint = routePointLabel(next.originPointId, routePointRows);
                    // A route cannot start and end at the same point; the
                    // picker already hides that option, this keeps typed input
                    // and server validation consistent.
                    if (next.originPointId && next.originPointId === next.destinationPointId) {
                        next.destinationPointId = "";
                        next.destinationPoint = "";
                    }
                }
                if ("destinationPointId" in patch) {
                    next.destinationPointId = String(patch.destinationPointId ?? "");
                    next.destinationPoint = routePointLabel(
                        next.destinationPointId,
                        routePointRows,
                    );
                    if (next.destinationPointId && next.destinationPointId === next.originPointId) {
                        next.originPointId = "";
                        next.originPoint = "";
                    }
                }
                if ("countryFromId" in patch || "countryToId" in patch) {
                    // Both references cleared → no direction at all (a saved row
                    // always has both; the draft must not keep a stale preview).
                    next.direction = rateDirectionPreview(
                        String(next.countryFromId ?? ""),
                        String(next.countryToId ?? ""),
                        (countryId) => countryById.get(countryId)?.market,
                    );
                }
                if ("transportTypeId" in patch) {
                    const transportId = String(patch.transportTypeId);
                    next.transportTypeName = transportLabelById.get(transportId) ?? "";
                    const allowed = vehicleOptionsByType.get(transportId) ?? [];
                    if (!allowed.some((option) => option.value === next.vehicleTypeId)) {
                        next.vehicleTypeId = "";
                        next.vehicleTypeName = "";
                    }
                }
                if ("vehicleTypeId" in patch) {
                    next.vehicleTypeName =
                        (vehicleOptionsByType.get(next.transportTypeId) ?? []).find(
                            (option) => option.value === String(patch.vehicleTypeId),
                        )?.label ?? "";
                }
                if ("productGroupId" in patch) {
                    Object.assign(
                        next,
                        productGroupPreview(String(next.productGroupId ?? ""), productGroupRows),
                    );
                }
                for (const [rubField, usdField] of RATE_PAIRS) {
                    if (rubField in patch) {
                        const rub = Number(patch[rubField]);
                        const pair = ratePair(
                            Number.isFinite(rub) ? rub : null,
                            null,
                            usdRate,
                            "rub",
                        );
                        next[rubField] = pair.rub;
                        next[usdField] = pair.usd;
                    } else if (usdField in patch) {
                        const usd = Number(patch[usdField]);
                        const pair = ratePair(
                            null,
                            Number.isFinite(usd) ? usd : null,
                            usdRate,
                            "usd",
                        );
                        next[rubField] = pair.rub;
                        next[usdField] = pair.usd;
                    }
                }
                // «Ставка за 1 тонну» is calculated: the rub sum and the sum of
                // the three already-computed dollar cells (not a fresh
                // conversion of the rub sum — rounding would disagree by cents).
                next.netRateRub = rateNetRub(
                    next.freightRateRub ?? 0,
                    next.pprRateRub ?? 0,
                    next.deliveryRateRub ?? 0,
                );
                next.netRateUsd = rateNetUsd(
                    next.freightRateUsd ?? 0,
                    next.pprRateUsd ?? 0,
                    next.deliveryRateUsd ?? 0,
                );
                return next;
            });
        },
        [
            countryById,
            countryOptions,
            orgOptions,
            productGroupRows,
            routePointRows,
            transportLabelById,
            usdRate,
            vehicleOptionsByType,
        ],
    );

    const requiredIdsFilled = useCallback(
        (current: RateDraft): boolean => {
            // An asset worker has no «Актив» cell: the server stamps their asset.
            const assetFilled = role === "asset_worker" || Boolean(current.assetId);
            if (
                !assetFilled ||
                !current.countryFromId ||
                !current.countryToId ||
                !current.transportTypeId ||
                !current.priceKind
            ) {
                return false;
            }
            const vehicleOptions = vehicleOptionsByType.get(current.transportTypeId) ?? [];
            if (vehicleOptions.length > 0 && !current.vehicleTypeId) return false;
            return true;
        },
        [role, vehicleOptionsByType],
    );

    const createFromDraft = useCallback(
        async (current: RateDraft): Promise<boolean> => {
            if (createPendingRef.current) return false;
            // Only the route half is required. Cost cells are created lazily in
            // the period where they are first typed, so an empty right half is
            // a perfectly valid new record.
            if (current.loadingTons === null || !Number.isFinite(current.loadingTons)) {
                return false;
            }
            const priceKind = current.priceKind;
            if (!priceKind) {
                toast.warning("Выберите «Индикатив» или «Прайс».");
                return false;
            }
            createPendingRef.current = true;
            setIsMutationPending(true);
            try {
                const payload: LogisticsRateCreatePayload = {
                    periodDate,
                    // The worker sends no asset: the server stamps the granted one.
                    assetId: role === "asset_worker" ? null : current.assetId,
                    productGroupId: current.productGroupId || null,
                    originPointId: current.originPointId || null,
                    destinationPointId: current.destinationPointId || null,
                    countryFromId: current.countryFromId,
                    countryToId: current.countryToId,
                    transportTypeId: current.transportTypeId,
                    vehicleTypeId: current.vehicleTypeId || null,
                    loadingTons: current.loadingTons ?? 0,
                    priceKind,
                };
                const created = await createLogisticsRate(payload);
                // Anything already typed on the right half becomes this period's
                // cost row. Send one side of each RUB/USD pair — the server
                // recomputes its counterpart with this period's FX rate.
                for (const [rubField, usdField] of RATE_PAIRS) {
                    const rub = current[rubField];
                    const usd = current[usdField];
                    const field = rub !== null ? rubField : usd !== null ? usdField : null;
                    const value = field === rubField ? rub : field === usdField ? usd : null;
                    if (field !== null && value !== null) {
                        await updateLogisticsRateCell(created.id, field, value, periodDate);
                    }
                }
                if (current.note.trim()) {
                    await updateLogisticsRateCell(
                        created.id,
                        "note",
                        current.note.trim(),
                        periodDate,
                    );
                }
                setDraft(emptyDraft());
                refresh();
                void refreshUndoState();
                toast.success("Ставка добавлена");
                return true;
            } catch (reason) {
                toast.danger("Не удалось добавить ставку", {
                    description: errorMessage(reason),
                });
                return false;
            } finally {
                createPendingRef.current = false;
                setIsMutationPending(false);
            }
        },
        [periodDate, refresh, refreshUndoState, role],
    );

    const handlePlaceholderCommit = useCallback(
        async (patch: Record<string, unknown>): Promise<boolean> => {
            applyDraftPatch(patch);
            const next = { ...draft, ...patch } as RateDraft;
            // The state update above is asynchronous; derive the counterpart of
            // a USD/RUB entry here too, so the completeness check sees it.
            for (const [rubField, usdField] of RATE_PAIRS) {
                if (usdField in patch && !(rubField in patch)) {
                    const usd = Number(patch[usdField]);
                    if (Number.isFinite(usd)) next[rubField] = rateRub(usd, usdRate);
                } else if (rubField in patch && !(usdField in patch)) {
                    const rub = Number(patch[rubField]);
                    if (Number.isFinite(rub)) next[usdField] = rateUsd(rub, usdRate);
                }
            }
            // Re-run the dependent names for the completeness check on the
            // merged draft (the state update above is asynchronous).
            if (
                "transportTypeId" in patch &&
                (vehicleOptionsByType.get(String(patch.transportTypeId)) ?? []).every(
                    (option) => option.value !== next.vehicleTypeId,
                )
            ) {
                next.vehicleTypeId = "";
            }
            if ("productGroupId" in patch) {
                Object.assign(
                    next,
                    productGroupPreview(String(next.productGroupId ?? ""), productGroupRows),
                );
            }
            if (requiredIdsFilled(next)) {
                await createFromDraft(next);
            }
            return true;
        },
        [
            applyDraftPatch,
            createFromDraft,
            draft,
            productGroupRows,
            requiredIdsFilled,
            usdRate,
            vehicleOptionsByType,
        ],
    );

    async function commit(updates: CellUpdate[]): Promise<boolean> {
        if (updates.length === 0 || pendingCommitRef.current) return false;
        // A paste can carry both currencies of one pair. The server accepts
        // only the typed one and recomputes its counterpart, so keep the LAST
        // field seen for each pair (the grid emits RUB before USD in column
        // order; the later cell is the one the user finished on).
        const seenPairs = new Set<string>();
        const selected: CellUpdate[] = [];
        for (let index = updates.length - 1; index >= 0; index -= 1) {
            const update = updates[index]!;
            const pair = RATE_PAIRS.find(
                ([rub, usd]) => rub === update.field || usd === update.field,
            );
            if (pair) {
                const key = `${update.rowId}:${pair[0]}`;
                if (seenPairs.has(key)) continue;
                seenPairs.add(key);
            }
            selected.push(update);
        }
        selected.reverse();
        const run = (async () => {
            setIsMutationPending(true);
            try {
                for (const update of selected) {
                    await updateLogisticsRateCell(
                        update.rowId,
                        update.field,
                        update.value,
                        periodDate,
                    );
                }
                return true;
            } catch (reason) {
                toast.danger("Изменения не сохранены", {
                    description: errorMessage(reason),
                });
                return false;
            } finally {
                setIsMutationPending(false);
                refresh();
                void refreshUndoState();
                pendingCommitRef.current = null;
            }
        })();
        pendingCommitRef.current = run;
        return run;
    }

    const handleSelectionChange = useCallback(
        (selection: { label: string | null; cellKeys: string[]; detail?: string | null }) => {
            publishSelection({
                selection,
                room,
                onLabel: onSelectionLabelChange,
                onDetail: onSelectionDetailChange,
            });
        },
        [onSelectionDetailChange, onSelectionLabelChange, room],
    );

    useEffect(() => {
        onResetState(buildGridResetState(gridRef, clearFilters));
    }, [clearFilters, onResetState]);

    // One row at a time, like the dictionary grids: select, confirm, delete.
    const selectedRow = useMemo(
        () => existingRows.find((row) => selectedRowIds.includes(String(row.id))),
        [existingRows, selectedRowIds],
    );
    const deleteLabel = selectedRow
        ? [
              String(selectedRow.assetName ?? ""),
              `${String(selectedRow.countryFromName ?? "")} → ${String(selectedRow.countryToName ?? "")}`,
          ]
              .filter(Boolean)
              .join(", ")
        : "";

    const deleteSelected = useCallback(() => {
        const row = selectedRow;
        if (!row) return;
        setDeleteOpen(false);
        setIsMutationPending(true);
        void (async () => {
            try {
                await deleteLogisticsRate(String(row.id));
                setSelectedRowIds([]);
                toast.success("Ставка удалена");
            } catch (reason) {
                toast.danger("Не удалось удалить ставку", { description: errorMessage(reason) });
            } finally {
                setIsMutationPending(false);
                refresh();
                void refreshUndoState();
            }
        })();
    }, [refresh, refreshUndoState, selectedRow]);

    useEffect(() => {
        onDeleteState({
            canDelete: selectedRowIds.length === 1 && !isMutationPending && isAdminRole,
            blockedReason:
                selectedRowIds.length === 1
                    ? isAdminRole
                        ? null
                        : "Удалять ставки может только администратор проекта."
                    : NO_ROW_SELECTED_REASON,
            onDelete: () => setDeleteOpen(true),
        });
    }, [isAdminRole, isMutationPending, onDeleteState, selectedRowIds.length]);

    const handleClipboardState = useGridClipboardActions(gridRef, onClipboardStateChange);

    const {
        pending: exportPending,
        exportTable,
        cancel: cancelExport,
    } = useTableExport({
        gridRef,
        fileName: () => exportFileName("logisticsRates", periodDate),
        request: (view, fileName) =>
            exportLogisticsTable({
                section: "logisticsRates",
                headerPinned,
                columns: view.columns,
                rowIds: view.rowIds,
                fileName,
                month,
                year,
            }),
    });
    useEffect(() => {
        onExportState({
            pending: exportPending,
            rowCount: data?.rows.length ?? 0,
            onExport: exportTable,
            cancel: cancelExport,
        });
    }, [data, exportPending, exportTable, cancelExport, onExportState]);

    if (error) {
        return <GridLoadError error={error} />;
    }
    if (data === null) {
        return <GridLoadingSkeleton />;
    }

    return (
        <div className="grid-viewport" aria-busy={isMutationPending || scopeStale}>
            {scopeStale ? (
                <ScopeStaleNotice>
                    Загружается выбранный период. Редактирование временно недоступно.
                </ScopeStaleNotice>
            ) : null}
            <GridErrorBoundary>
                <DataGrid
                    ref={gridRef}
                    section="logisticsRates"
                    rows={gridRows}
                    isAdmin={canEdit}
                    showAssetColumn={false}
                    readOnly={!canEdit || isMutationPending || scopeStale}
                    hasBaseline={false}
                    headerPinned={headerPinned}
                    showServiceColumns={showServiceColumns}
                    onServiceColumnsChange={onServiceColumnsChange}
                    rowHeight={rowHeight}
                    fillDirection={fillDirection}
                    scrollPosition={{ form: "logistics:logisticsRates" }}
                    assets={NO_REFERENCES}
                    deliveryBases={NO_REFERENCES}
                    onCommit={commit}
                    onPlaceholderCommit={handlePlaceholderCommit}
                    onCommitFailed={refresh}
                    onSelectedRowsChange={(selection) => setSelectedRowIds(selection.ids)}
                    onValidationError={gridWarnings.onValidationError}
                    onLockedCellEdit={gridWarnings.onLockedCellEdit}
                    onPasteSkipped={gridWarnings.onPasteSkipped}
                    onPasteTruncated={gridWarnings.onPasteTruncated}
                    onViewStatsChange={onGridStatsChange}
                    onClipboardStateChange={handleClipboardState}
                    onSelectionChange={handleSelectionChange}
                    filters={filters}
                    onFiltersChange={setFilters}
                    columnDescriptors={columnDescriptors}
                    remoteLocks={remoteLocks}
                    remotePresence={remotePresence}
                    remoteCellInfo={remoteCellInfo}
                    onAcquireLease={(keys) => room.acquireLeases(keys)}
                    onReleaseLease={(keys) => room.releaseLeases(keys)}
                />
            </GridErrorBoundary>
            <DeleteRecordDialog
                isOpen={deleteOpen}
                isPending={isMutationPending}
                label={deleteLabel}
                count={1}
                onOpenChange={setDeleteOpen}
                onConfirm={deleteSelected}
            />
        </div>
    );
}
