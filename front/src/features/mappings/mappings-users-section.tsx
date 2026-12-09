"use client";

import { toast } from "@heroui/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
    createMappingsUser,
    deleteMappingsUser,
    exportMappingsTable,
    getMappingsUsers,
    getMappingsUsersUndoState,
    redoMappingsUsers,
    undoMappingsUsers,
    updateMappingsUser,
    type MappingsUser,
    type MappingsUserCreatePayload,
} from "@/shared/api/mappings";
import type { CellUpdate } from "@/shared/api/raw-materials";
import { useCollabRoom, type CollabRoom } from "@/shared/collab/use-collab-room";
import { useRemoteCellMaps } from "@/shared/collab/use-remote-cell-maps";
import { isValidEmail } from "@/shared/email";
import { DataGrid, type DataGridHandle } from "@/shared/grid/data-grid";
import { draftRowScope, useDraftRowState } from "@/shared/grid/draft-row-store";
import { exportFileName, type ReferenceOption, type GridRow } from "@/shared/grid/grid-config";
import { buildGridResetState } from "@/shared/grid/grid-reset-state";
import type { GridViewStats } from "@/shared/grid/grid-types";
import { useGridColumnFilters } from "@/shared/grid/use-grid-column-filters";
import { useScopedAsyncData } from "@/shared/hooks/use-scoped-async-data";
import { DeleteRecordDialog, NO_ROW_SELECTED_REASON } from "@/shared/ui/action-items";
import { GridErrorBoundary } from "@/shared/ui/grid-error-boundary";
import { GridLoadingSkeleton } from "@/shared/ui/grid-loading-skeleton";
import { gridWarningHandlers } from "@/shared/ui/grid-warnings";
import {
    errorMessage,
    publishSelection,
    toGridRow,
    trimmedText,
    type ClipboardActions,
} from "@/shared/ui/text-helpers";
import { useGridClipboardActions } from "@/shared/ui/use-grid-clipboard-actions";
import { useTableExport, type ExportMode } from "@/shared/ui/use-table-export";
import type { FillDirection } from "@/shared/ui/use-view-state";
import { GridLoadError } from "@/shared/ui/workspace-feedback";

const gridWarnings = gridWarningHandlers({ lockedVerb: "редактирует" });
const NO_REFERENCES: ReferenceOption[] = [];
const SECTION = "mappingsUsers";
const USER_FIELDS = ["fullname", "role"] as const;

const PLACEHOLDER_ID_PREFIX = "new";

type UserDraft = Record<string, unknown>;

function initialPlaceholderDraft(): UserDraft {
    // Creation fires as soon as a valid email is entered; the default role is
    // «Администратор» and ФИО stays optional.
    return { email: "", fullname: "", role: "admin" };
}

function placeholderRow(draft: UserDraft): GridRow {
    return {
        ...draft,
        id: `${PLACEHOLDER_ID_PREFIX}:${SECTION}`,
        rowState: "unchanged",
        changedFields: [],
        isDeleted: false,
        canonicalCells: {},
        isPlaceholder: true,
    };
}

function placeholderPayload(draft: UserDraft): MappingsUserCreatePayload | null {
    const email = trimmedText(String(draft.email ?? "")).toLowerCase();
    if (!isValidEmail(email)) return null;
    const fullname = trimmedText(String(draft.fullname ?? ""));
    // A suggested user's ФИО is required; a custom email leaves it optional.
    if (draft.emailCustom !== true && !fullname) return null;
    return {
        email,
        fullname: fullname || null,
        role: draft.role === "blocked" ? "blocked" : "admin",
    };
}

type ExportState = {
    pending: boolean;
    rowCount: number;
    onExport: (mode: ExportMode, valuesOnly?: boolean) => void;
    cancel?: (() => void) | undefined;
};

export function MappingsUsersSection({
    currentUserEmail,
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
    /** Own row is never editable, locally or on the server. */
    currentUserEmail: string;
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
    const [deleteOpen, setDeleteOpen] = useState(false);
    const [selectedIds, setSelectedIds] = useState<string[]>([]);
    const [pending, setPending] = useState(false);
    const pendingCommitRef = useRef<Promise<boolean> | null>(null);
    const [placeholderDraft, setPlaceholderDraft] = useDraftRowState<UserDraft>(
        draftRowScope("mappings", SECTION),
        initialPlaceholderDraft,
    );
    const placeholderDraftRef = useRef(placeholderDraft);
    const placeholderCreatePendingRef = useRef(false);
    const [undoState, setUndoState] = useState({ canUndo: false, canRedo: false });
    const { filters, setFilters, clearFilters } = useGridColumnFilters("mappings", SECTION);

    const loader = useCallback(() => getMappingsUsers(), []);
    const { data, error, loading, loadedScope } = useScopedAsyncData(SECTION, loader, [
        loader,
        reloadKey,
    ]);
    const refresh = useCallback(() => setReloadKey((key) => key + 1), []);
    const scopeStale = loading || loadedScope !== SECTION;

    const room = useCollabRoom({
        projectKey: "mappings",
        section: SECTION,
        reportMonth: null,
        enabled: true,
        onCellChanged: () => refresh(),
        onRowsChanged: refresh,
        onReconnect: refresh,
    });
    const { remoteLocks, remotePresence, remoteCellInfo } = useRemoteCellMaps(room);
    useEffect(() => {
        onRoomChange(room);
        return () => onRoomChange(null);
    }, [onRoomChange, room]);

    const refreshUndo = useCallback(async () => {
        try {
            setUndoState(await getMappingsUsersUndoState());
        } catch {
            setUndoState({ canUndo: false, canRedo: false });
        }
    }, []);
    useEffect(() => {
        void refreshUndo();
    }, [refreshUndo]);

    const runUndo = useCallback(async () => {
        if (pendingCommitRef.current) await pendingCommitRef.current;
        try {
            const result = await undoMappingsUsers();
            if (!result.applied)
                toast.warning("Отменить не удалось", { description: result.reason });
            refresh();
            void refreshUndo();
        } catch (reason) {
            toast.danger("Не удалось отменить изменение", { description: errorMessage(reason) });
        }
    }, [refresh, refreshUndo]);
    const runRedo = useCallback(async () => {
        if (pendingCommitRef.current) await pendingCommitRef.current;
        try {
            const result = await redoMappingsUsers();
            if (!result.applied)
                toast.warning("Повторить не удалось", { description: result.reason });
            refresh();
            void refreshUndo();
        } catch (reason) {
            toast.danger("Не удалось повторить изменение", { description: errorMessage(reason) });
        }
    }, [refresh, refreshUndo]);
    useEffect(() => {
        onUndoStateChange({
            canUndo: undoState.canUndo,
            canRedo: undoState.canRedo,
            onUndo: () => void runUndo(),
            onRedo: () => void runRedo(),
        });
    }, [onUndoStateChange, runRedo, runUndo, undoState.canRedo, undoState.canUndo]);

    useEffect(() => {
        placeholderDraftRef.current = placeholderDraft;
    }, [placeholderDraft]);

    const rows = useMemo<GridRow[]>(() => {
        const base = (data ?? []).map((row: MappingsUser) => {
            const gridRow = toGridRow(row);
            gridRow.canonicalCells = {};
            for (const field of USER_FIELDS) {
                gridRow.canonicalCells[field] = `app_users/${row.id}/${field}`;
            }
            // Self-edit is forbidden everywhere: lock BOTH editable cells
            // and mark the row read-only so the editor never opens.
            if (row.email.toLowerCase() === currentUserEmail.toLowerCase()) {
                gridRow.readOnlyRow = true;
                gridRow.lockedCells = ["email", "fullname", "role"];
                gridRow.cellTitle = () => "Нельзя редактировать собственную запись.";
            } else {
                gridRow.lockedCells = ["email"];
            }
            return gridRow;
        });
        return [...base, placeholderRow(placeholderDraft)];
    }, [currentUserEmail, data, placeholderDraft]);

    const commit = useCallback(
        async (updates: CellUpdate[]): Promise<boolean> => {
            if (updates.length === 0 || pendingCommitRef.current) return false;
            const run = (async () => {
                setPending(true);
                try {
                    for (const update of updates) {
                        await updateMappingsUser(update.rowId, { [update.field]: update.value });
                    }
                    return true;
                } catch (reason) {
                    toast.danger("Изменения не сохранены", { description: errorMessage(reason) });
                    return false;
                } finally {
                    setPending(false);
                    refresh();
                    void refreshUndo();
                    pendingCommitRef.current = null;
                }
            })();
            pendingCommitRef.current = run;
            return run;
        },
        [refresh, refreshUndo],
    );

    const selected = useMemo(
        () => (data ?? []).find((row) => selectedIds.includes(row.id)),
        [data, selectedIds],
    );
    const remove = useCallback(() => {
        const row = selected;
        if (!row) return;
        setDeleteOpen(false);
        setPending(true);
        void (async () => {
            try {
                await deleteMappingsUser(row.id);
                setSelectedIds([]);
                toast.success("Пользователь удалён из проекта");
            } catch (reason) {
                toast.danger("Не удалось удалить пользователя", {
                    description: errorMessage(reason),
                });
            } finally {
                setPending(false);
                refresh();
                void refreshUndo();
            }
        })();
    }, [refresh, refreshUndo, selected]);

    useEffect(() => {
        onDeleteState({
            canDelete: selectedIds.length === 1 && !pending,
            blockedReason: selectedIds.length === 1 ? null : NO_ROW_SELECTED_REASON,
            onDelete: () => setDeleteOpen(true),
        });
    }, [onDeleteState, pending, selectedIds.length]);
    const createRecord = useCallback(
        async (payload: MappingsUserCreatePayload) => {
            if (placeholderCreatePendingRef.current) return;
            placeholderCreatePendingRef.current = true;
            setPending(true);
            try {
                await createMappingsUser(payload);
                refresh();
                void refreshUndo();
                toast.success("Пользователь добавлен");
                const next = initialPlaceholderDraft();
                placeholderDraftRef.current = next;
                setPlaceholderDraft(next);
            } catch (reason) {
                toast.danger("Не удалось добавить пользователя", {
                    description: errorMessage(reason),
                });
            } finally {
                placeholderCreatePendingRef.current = false;
                setPending(false);
            }
        },
        [refresh, refreshUndo],
    );

    // Stable identity: `onPlaceholderCommit` feeds the columns memo, so an
    // inline function would rebuild columns (and focus) on every render.
    const commitPlaceholderPatch = useCallback(
        async function (patch: Record<string, unknown>): Promise<boolean> {
            if (pending) return true;
            const next = { ...placeholderDraftRef.current, ...patch };
            placeholderDraftRef.current = next;
            setPlaceholderDraft(next);
            const payload = placeholderPayload(next);
            if (payload) await createRecord(payload);
            return true;
        },
        [createRecord, pending],
    );

    const handleClipboard = useGridClipboardActions(gridRef, onClipboardStateChange);
    const handleSelection = useCallback(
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
            rowCount: data?.length ?? 0,
            onExport: exportTable,
            cancel: cancelExport,
        });
    }, [cancelExport, data, exportPending, exportTable, onExportState]);

    if (error) return <GridLoadError error={error} />;
    if (scopeStale) return <GridLoadingSkeleton />;

    return (
        <div className="grid-viewport" aria-busy={pending || scopeStale}>
            <GridErrorBoundary>
                <DataGrid
                    ref={gridRef}
                    section={SECTION}
                    rows={rows}
                    isAdmin
                    showAssetColumn={false}
                    readOnly={pending || scopeStale}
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
                    onPlaceholderCommit={commitPlaceholderPatch}
                    onCommitFailed={refresh}
                    onSelectedRowsChange={(selection) => setSelectedIds(selection.ids)}
                    onValidationError={gridWarnings.onValidationError}
                    onViewStatsChange={onGridStatsChange}
                    onClipboardStateChange={handleClipboard}
                    onSelectionChange={handleSelection}
                    filters={filters}
                    onFiltersChange={setFilters}
                    remoteLocks={remoteLocks}
                    remotePresence={remotePresence}
                    remoteCellInfo={remoteCellInfo}
                    onAcquireLease={(keys) => room.acquireLeases(keys)}
                    onReleaseLease={(keys) => room.releaseLeases(keys)}
                />
            </GridErrorBoundary>
            <DeleteRecordDialog
                isOpen={deleteOpen}
                isPending={pending}
                label={[selected?.email, selected?.fullname].filter(Boolean).join(" — ")}
                count={1}
                onOpenChange={setDeleteOpen}
                onConfirm={remove}
            />
        </div>
    );
}
