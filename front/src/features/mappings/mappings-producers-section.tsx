"use client";

import { toast } from "@heroui/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
    createProducerMappingRow,
    deleteProducerMappingRow,
    exportMappingsTable,
    getMappingsOrgs,
    getMappingsProducts,
    getProducerMappingRows,
    getProducerMappingsUndoState,
    redoProducerMappings,
    undoProducerMappings,
    updateProducerMappingCell,
    type ProducerMappingRow,
} from "@/shared/api/mappings";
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

import {
    MAPPINGS_PRODUCER_EDITABLE_FIELDS,
    producerDisplayPatch,
    producerMappingDescriptors,
} from "./mappings-descriptors";

const gridWarnings = gridWarningHandlers({ lockedVerb: "редактирует" });
const NO_REFERENCES: ReferenceOption[] = [];
const NEW_MAPPING_ID = "new-producer-mapping";
const SECTION = "mappingsProducers";
const TABLE = "m_product_producer_mappings";

type ProducerDraft = {
    productId: string;
    productName: string;
    resellerId: string;
    resellerPrefixRu: string;
    actualProducerId: string;
    actualProducerPrefixRu: string;
    periodStart: string;
    periodEnd: string;
};

function emptyDraft(): ProducerDraft {
    return {
        productId: "",
        productName: "",
        resellerId: "",
        resellerPrefixRu: "",
        actualProducerId: "",
        actualProducerPrefixRu: "",
        periodStart: "",
        periodEnd: "",
    };
}

function draftRow(draft: ProducerDraft): GridRow {
    return {
        ...draft,
        id: NEW_MAPPING_ID,
        rowState: "new",
        changedFields: [],
        isDeleted: false,
        isPlaceholder: true,
    };
}

type ExportState = {
    pending: boolean;
    rowCount: number;
    onExport: (mode: ExportMode, valuesOnly?: boolean) => void;
    cancel?: (() => void) | undefined;
};

export function MappingsProducersSection({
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
    onRoomChange,
}: {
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
    onExportState: (state: ExportState) => void;
    onRoomChange: (room: CollabRoom | null) => void;
}) {
    const gridRef = useRef<DataGridHandle>(null);
    const [reloadKey, setReloadKey] = useState(0);
    const [draft, setDraft] = useDraftRowState<ProducerDraft>(
        draftRowScope("mappings", SECTION),
        emptyDraft,
    );
    const [deleteOpen, setDeleteOpen] = useState(false);
    const [selectedRowIds, setSelectedRowIds] = useState<string[]>([]);
    const [isMutationPending, setIsMutationPending] = useState(false);
    const pendingCommitRef = useRef<Promise<boolean> | null>(null);
    const readStartedAtRef = useRef<number | null>(null);
    const [remoteCellValues, setRemoteCellValues] = useState<Map<string, RevisionedRemoteCell>>(
        new Map(),
    );
    const [undoState, setUndoState] = useState({ canUndo: false, canRedo: false });
    const { filters, setFilters, clearFilters } = useGridColumnFilters("mappings", SECTION);

    const loader = useCallback(() => {
        readStartedAtRef.current = Date.now();
        return getProducerMappingRows();
    }, []);
    const { data, error, loading, loadedScope } = useScopedAsyncData(SECTION, loader, [
        loader,
        reloadKey,
    ]);
    const refresh = useCallback(() => setReloadKey((key) => key + 1), []);
    const scopeStale = loading || loadedScope !== SECTION;

    const { data: products } = useAsyncData(() => getMappingsProducts(), []);
    const { data: orgs } = useAsyncData(() => getMappingsOrgs(), []);
    const productOptions = useMemo<SelectOption[]>(
        () =>
            (products?.rows ?? []).map((row) => ({
                value: row.id,
                label: `${row.fullname} (${row.code})`,
            })),
        [products],
    );
    const orgOptions = useMemo<SelectOption[]>(
        () => (orgs?.rows ?? []).map((row) => ({ value: row.id, label: row.prefixRu })),
        [orgs],
    );
    const options = useMemo(
        () => ({ productId: productOptions, resellerId: orgOptions, actualProducerId: orgOptions }),
        [orgOptions, productOptions],
    );
    const columnDescriptors = useMemo(
        () => producerMappingDescriptors(productOptions, orgOptions),
        [orgOptions, productOptions],
    );

    const selfCellHandlerRef = useRef<(event: CollabCellChanged) => void>(() => {});
    const room = useCollabRoom({
        projectKey: "mappings",
        section: SECTION,
        reportMonth: null,
        enabled: true,
        onCellChanged: (event) => selfCellHandlerRef.current(event),
        onRowsChanged: refresh,
        onReconnect: () => {
            setRemoteCellValues(new Map());
            refresh();
        },
    });
    selfCellHandlerRef.current = (event) => {
        if (event.section !== SECTION) return;
        const key = `${TABLE}/${event.rowId}/${event.field}`;
        setRemoteCellValues((current) =>
            applyRevisionedRemoteCell(current, key, event, readStartedAtRef.current),
        );
    };
    const { remoteLocks, remotePresence, remoteCellInfo } = useRemoteCellMaps(room);
    useEffect(() => {
        onRoomChange(room);
        return () => onRoomChange(null);
    }, [onRoomChange, room]);

    const refreshUndoState = useCallback(async () => {
        try {
            setUndoState(await getProducerMappingsUndoState());
        } catch {
            setUndoState({ canUndo: false, canRedo: false });
        }
    }, []);
    useEffect(() => {
        void refreshUndoState();
    }, [refreshUndoState]);

    const runUndo = useCallback(async () => {
        if (pendingCommitRef.current) await pendingCommitRef.current;
        try {
            const result = await undoProducerMappings();
            if (!result.applied)
                toast.warning("Отменить не удалось", { description: result.reason });
            refresh();
            void refreshUndoState();
        } catch (reason) {
            toast.danger("Не удалось отменить изменение", { description: errorMessage(reason) });
        }
    }, [refresh, refreshUndoState]);

    const runRedo = useCallback(async () => {
        if (pendingCommitRef.current) await pendingCommitRef.current;
        try {
            const result = await redoProducerMappings();
            if (!result.applied)
                toast.warning("Повторить не удалось", { description: result.reason });
            refresh();
            void refreshUndoState();
        } catch (reason) {
            toast.danger("Не удалось повторить изменение", { description: errorMessage(reason) });
        }
    }, [refresh, refreshUndoState]);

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
        return rows.map((row: ProducerMappingRow) => {
            const gridRow = toGridRow(row);
            gridRow.canonicalCells = {};
            for (const field of MAPPINGS_PRODUCER_EDITABLE_FIELDS) {
                const key = `${TABLE}/${row.id}/${field}`;
                gridRow.canonicalCells[field] = key;
                const remote = remoteCellValues.get(key);
                if (remote !== undefined) {
                    gridRow[field] = remote.value;
                    Object.assign(
                        gridRow,
                        producerDisplayPatch(gridRow, field, String(remote.value), options),
                    );
                }
            }
            return gridRow;
        });
    }, [data, options, remoteCellValues]);

    const gridRows = useMemo(() => [...existingRows, draftRow(draft)], [draft, existingRows]);

    const handlePlaceholderCommit = useCallback(
        async (patch: Record<string, unknown>): Promise<boolean> => {
            // Mirror picked labels into the draft so they stay visible until the
            // row is re-read from the server.
            const merged = { ...draft, ...patch } as ProducerDraft;
            const withLabels: Record<string, unknown> = { ...patch };
            for (const field of ["productId", "resellerId", "actualProducerId"] as const) {
                if (field in patch) {
                    Object.assign(
                        withLabels,
                        producerDisplayPatch(merged, field, String(patch[field]), options),
                    );
                }
            }
            setDraft((current) => ({ ...current, ...withLabels }) as ProducerDraft);
            const next = { ...merged, ...withLabels } as ProducerDraft;
            if (
                !next.productId ||
                !next.resellerId ||
                !next.actualProducerId ||
                !next.periodStart ||
                !next.periodEnd
            ) {
                return true; // the draft stays local until every field is filled
            }
            if (next.resellerId === next.actualProducerId) {
                toast.warning("Продавец и реальный производитель должны быть разными активами");
                return true;
            }
            if (next.periodEnd <= next.periodStart) {
                toast.warning("Конец периода должен быть позже начала");
                return true;
            }
            try {
                await createProducerMappingRow({
                    productId: next.productId,
                    resellerId: next.resellerId,
                    actualProducerId: next.actualProducerId,
                    periodStart: next.periodStart,
                    periodEnd: next.periodEnd,
                });
                setDraft(emptyDraft());
                refresh();
                void refreshUndoState();
                toast.success("Мэппинг добавлен");
            } catch (reason) {
                toast.danger("Не удалось добавить мэппинг", { description: errorMessage(reason) });
            }
            return true;
        },
        [draft, options, refresh, refreshUndoState],
    );

    const commit = useCallback(
        async (updates: CellUpdate[]): Promise<boolean> => {
            if (updates.length === 0 || pendingCommitRef.current) return false;
            const run = (async () => {
                setIsMutationPending(true);
                try {
                    for (const update of updates) {
                        if (update.rowId === NEW_MAPPING_ID) continue;
                        await updateProducerMappingCell(update.rowId, update.field, update.value);
                    }
                    return true;
                } catch (reason) {
                    toast.danger("Изменения не сохранены", { description: errorMessage(reason) });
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
        },
        [refresh, refreshUndoState],
    );

    const selectedRow = useMemo(
        () => existingRows.find((row) => selectedRowIds.includes(String(row.id))),
        [existingRows, selectedRowIds],
    );

    const deleteSelected = useCallback(() => {
        const row = selectedRow;
        if (!row) return;
        setDeleteOpen(false);
        setIsMutationPending(true);
        void (async () => {
            try {
                await deleteProducerMappingRow(String(row.id));
                setSelectedRowIds([]);
                toast.success("Мэппинг удалён");
            } catch (reason) {
                toast.danger("Не удалось удалить мэппинг", { description: errorMessage(reason) });
            } finally {
                setIsMutationPending(false);
                refresh();
                void refreshUndoState();
            }
        })();
    }, [refresh, refreshUndoState, selectedRow]);

    useEffect(() => {
        onDeleteState({
            canDelete: selectedRowIds.length === 1 && !isMutationPending,
            blockedReason: selectedRowIds.length === 1 ? null : NO_ROW_SELECTED_REASON,
            onDelete: () => setDeleteOpen(true),
        });
    }, [isMutationPending, onDeleteState, selectedRowIds.length]);

    const handleClipboardState = useGridClipboardActions(gridRef, onClipboardStateChange);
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

    const {
        pending: exportPending,
        exportTable,
        cancel: cancelExport,
    } = useTableExport({
        gridRef,
        fileName: () => exportFileName(SECTION, null),
        request: (view, fileName) =>
            exportMappingsTable({
                section: SECTION,
                headerPinned,
                columns: view.columns,
                rowIds: view.rowIds,
                fileName,
            }),
    });
    useEffect(() => {
        onExportState({
            pending: exportPending,
            rowCount: data?.rows.length ?? 0,
            onExport: exportTable,
            cancel: cancelExport,
        });
    }, [cancelExport, data, exportPending, exportTable, onExportState]);

    if (error) return <GridLoadError error={error} />;
    if (data === null) return <GridLoadingSkeleton />;

    return (
        <div className="grid-viewport" aria-busy={isMutationPending || scopeStale}>
            {scopeStale ? (
                <ScopeStaleNotice>
                    Загружается таблица мэппингов продуктов и производителей.
                </ScopeStaleNotice>
            ) : null}
            <GridErrorBoundary>
                <DataGrid
                    ref={gridRef}
                    section={SECTION}
                    rows={gridRows}
                    isAdmin
                    showAssetColumn={false}
                    readOnly={isMutationPending || scopeStale}
                    hasBaseline={false}
                    headerPinned={headerPinned}
                    showServiceColumns={showServiceColumns}
                    onServiceColumnsChange={onServiceColumnsChange}
                    rowHeight={rowHeight}
                    fillDirection={fillDirection}
                    scrollPosition={{ form: `mappings:${SECTION}` }}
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
                label={String(selectedRow?.productName ?? "")}
                count={1}
                onOpenChange={setDeleteOpen}
                onConfirm={deleteSelected}
            />
        </div>
    );
}
