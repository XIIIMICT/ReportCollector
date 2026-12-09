"use client";

import { toast } from "@heroui/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
    createLogisticsUser,
    deleteLogisticsUser,
    exportLogisticsTable,
    getLogisticsOrgs,
    getLogisticsUsers,
    getLogisticsUsersUndoState,
    redoLogisticsUsers,
    undoLogisticsUsers,
    updateLogisticsUserCell,
    type LogisticsRole,
    type LogisticsUserCreatePayload,
    type LogisticsUserRow,
} from "@/shared/api/logistics";
import type { CellUpdate } from "@/shared/api/raw-materials";
import {
    applyRevisionedRemoteCell,
    type RevisionedRemoteCell,
} from "@/shared/collab/revisioned-remote-cells";
import { useCollabRoom, type CollabRoom } from "@/shared/collab/use-collab-room";
import { useRemoteCellMaps } from "@/shared/collab/use-remote-cell-maps";
import type { CollabCellChanged } from "@/shared/collab/ws-client";
import { isValidEmail } from "@/shared/email";
import { DataGrid, type DataGridHandle } from "@/shared/grid/data-grid";
import { draftRowScope, useDraftRowState } from "@/shared/grid/draft-row-store";
import { exportFileName, type GridRow, type ReferenceOption } from "@/shared/grid/grid-config";
import { buildGridResetState } from "@/shared/grid/grid-reset-state";
import type { GridViewStats } from "@/shared/grid/grid-types";
import { useGridColumnFilters } from "@/shared/grid/use-grid-column-filters";
import { useAsyncData } from "@/shared/hooks/use-async-data";
import { NO_ROW_SELECTED_REASON, DeleteRecordDialog } from "@/shared/ui/action-items";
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
const USER_TABLE = "app_users";
/** The cells the grid edits; the server keeps the same closed list for leases/undo. */
const USER_EDITABLE_FIELDS = ["fullname", "role", "assetNames"] as const;
const EMPTY_UNDO_STATE = { canUndo: false, canRedo: false };
const PLACEHOLDER_ID_PREFIX = "new";

type UserDraft = Record<string, unknown>;

function initialPlaceholderDraft(): UserDraft {
    // Creation fires as soon as a valid email is entered; the default role is
    // «Заблокирован», so no asset grants are required.
    return { email: "", fullname: "", role: "blocked", assetNames: [] };
}

function placeholderRow(draft: UserDraft): GridRow {
    return {
        ...draft,
        id: `${PLACEHOLDER_ID_PREFIX}:logisticsUsers`,
        rowState: "unchanged",
        changedFields: [],
        isDeleted: false,
        canonicalCells: {},
        isPlaceholder: true,
    };
}

function placeholderPayload(draft: UserDraft): LogisticsUserCreatePayload | null {
    const email = trimmedText(String(draft.email ?? "")).toLowerCase();
    if (!isValidEmail(email)) return null;
    const fullname = trimmedText(String(draft.fullname ?? ""));
    // A suggested user's ФИО is required; a custom email leaves it optional.
    if (draft.emailCustom !== true && !fullname) return null;
    const role = String(draft.role ?? "blocked") as LogisticsRole;
    return {
        email,
        // The grid edits asset NAMES; the server resolves them to `dict.orgs` ids.
        fullname: null,
        role,
        assetIds:
            role === "asset_worker" && Array.isArray(draft.assetNames)
                ? draft.assetNames.map(String)
                : [],
    };
}

/** The signed-in admin never edits or deletes their own membership. */
function isSelfRow(row: GridRow | undefined, currentUserEmail: string | undefined): boolean {
    return (
        currentUserEmail !== undefined &&
        String(row?.email ?? "").toLowerCase() === currentUserEmail.toLowerCase()
    );
}

/** The grants travel as a journal value (`{ids, names}`); the cell shows names. */
function assetNamesOf(value: unknown): string[] {
    if (Array.isArray(value)) return value.map(String);
    if (value !== null && typeof value === "object") {
        const names = (value as { names?: unknown }).names;
        if (Array.isArray(names)) return names.map(String);
    }
    return [];
}

/**
 * The «Пользователи» dictionary of «Логистика».
 *
 * A membership is a ROLE — administrator, reviewer, asset worker or blocked —
 * and an asset-worker role additionally carries `dict.orgs` grants. The access
 * flag is derived from the role server-side, so the grid edits the role only;
 * the asset cell stays locked (and explains itself on hover) for every other
 * role. The dictionary collaborates like every other users grid (admin-only
 * room, leases, presence) and every edit is journaled for undo/redo.
 */
export function LogisticsUsersSection({
    currentUserEmail,
    keycloakEnabled,
    headerPinned,
    showServiceColumns,
    onServiceColumnsChange,
    rowHeight,
    fillDirection,
    onGridStatsChange,
    onSelectionLabelChange,
    onSelectionDetailChange,
    onClipboardStateChange,
    onResetState,
    onDeleteState,
    onExportState,
    onUndoStateChange,
    onRoomChange,
}: {
    /** The signed-in admin's email; their own row is view-only. */
    currentUserEmail: string | undefined;
    keycloakEnabled: boolean;
    headerPinned: boolean;
    showServiceColumns: boolean;
    onServiceColumnsChange: (visible: boolean) => void;
    rowHeight: number;
    fillDirection?: FillDirection | undefined;
    onGridStatsChange: (stats: GridViewStats) => void;
    onSelectionLabelChange: (label: string | null) => void;
    onSelectionDetailChange: (detail: string | null) => void;
    onClipboardStateChange: (state: ClipboardActions) => void;
    onResetState: (state: {
        resetColumnWidths: () => void;
        resetFiltersSorting: () => void;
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
    onUndoStateChange: (state: {
        canUndo: boolean;
        canRedo: boolean;
        onUndo: () => void;
        onRedo: () => void;
    }) => void;
    onRoomChange: (room: CollabRoom | null) => void;
}) {
    const gridRef = useRef<DataGridHandle>(null);
    const [reloadKey, setReloadKey] = useState(0);
    const [selectedRowIds, setSelectedRowIds] = useState<string[]>([]);
    const [deleteOpen, setDeleteOpen] = useState(false);
    const [isMutationPending, setIsMutationPending] = useState(false);
    const pendingCommitRef = useRef<Promise<boolean> | null>(null);
    const [placeholderDraft, setPlaceholderDraft] = useDraftRowState<UserDraft>(
        draftRowScope("logistics", "logisticsUsers"),
        initialPlaceholderDraft,
    );
    const placeholderDraftRef = useRef(placeholderDraft);
    const placeholderCreatePendingRef = useRef(false);
    const { filters, setFilters, clearFilters } = useGridColumnFilters(
        "logistics",
        "logisticsUsers",
    );
    const { data: rows, error } = useAsyncData<LogisticsUserRow[]>(
        () => getLogisticsUsers(),
        [reloadKey],
    );
    const { data: orgs } = useAsyncData(() => getLogisticsOrgs(), []);
    const refresh = useCallback(() => setReloadKey((key) => key + 1), []);
    const readStartedAtRef = useRef<number | null>(null);
    const [remoteCellValues, setRemoteCellValues] = useState<Map<string, RevisionedRemoteCell>>(
        new Map(),
    );
    const [undoState, setUndoState] = useState(EMPTY_UNDO_STATE);
    const selfCellHandlerRef = useRef<(event: CollabCellChanged) => void>(() => {});
    const room = useCollabRoom({
        projectKey: "logistics",
        section: "logisticsUsers",
        reportMonth: null,
        enabled: true, // the whole tab is admin-only
        onCellChanged: (event) => selfCellHandlerRef.current(event),
        onRowsChanged: refresh,
        onReconnect: () => {
            setRemoteCellValues(new Map());
            refresh();
        },
    });
    selfCellHandlerRef.current = (event) => {
        if (event.section !== "logisticsUsers") return;
        const key = `${USER_TABLE}/${event.rowId}/${event.field}`;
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
        if (rows !== null) readStartedAtRef.current = Date.now();
    }, [rows]);

    const refreshUndoState = useCallback(async () => {
        try {
            setUndoState(await getLogisticsUsersUndoState());
        } catch {
            setUndoState(EMPTY_UNDO_STATE);
        }
    }, []);

    useEffect(() => {
        void refreshUndoState();
    }, [refreshUndoState]);

    const {
        pending: exportPending,
        exportTable,
        cancel: cancelExport,
    } = useTableExport({
        gridRef,
        fileName: () => exportFileName("logisticsUsers", null),
        request: (view, fileName) =>
            exportLogisticsTable({
                section: "logisticsUsers",
                headerPinned,
                columns: view.columns,
                rowIds: view.rowIds,
                fileName,
            }),
    });
    useEffect(() => {
        onExportState({
            pending: exportPending,
            rowCount: rows?.length ?? 0,
            onExport: exportTable,
            cancel: cancelExport,
        });
    }, [exportPending, exportTable, cancelExport, onExportState, rows]);
    const assetReference = useMemo<ReferenceOption[]>(
        () => (orgs?.rows ?? []).map((row) => ({ id: row.id, name: row.prefixRu })),
        [orgs],
    );
    useEffect(() => {
        placeholderDraftRef.current = placeholderDraft;
    }, [placeholderDraft]);
    const gridRows = useMemo<GridRow[]>(() => {
        const base = (rows ?? []).map((row) => {
            const gridRow = toGridRow(row);
            if (room) {
                gridRow.canonicalCells = {};
                for (const field of USER_EDITABLE_FIELDS) {
                    const key = `${USER_TABLE}/${row.id}/${field}`;
                    gridRow.canonicalCells[field] = key;
                    const remote = remoteCellValues.get(key);
                    if (remote === undefined) continue;
                    gridRow[field] =
                        field === "assetNames" ? assetNamesOf(remote.value) : remote.value;
                }
            }
            // The asset grants belong to the asset-worker role only — also
            // after a REMOTE role change re-derives the lock.
            gridRow.lockedCells = String(gridRow.role) === "asset_worker" ? [] : ["assetNames"];
            // A user picked from the suggest list keeps an immutable ФИО.
            if (row.fullname) gridRow.fullnameLocked = true;
            // Own membership is view-only: no role/asset edit, no paste.
            if (isSelfRow(gridRow, currentUserEmail)) {
                gridRow.readOnlyRow = true;
                gridRow.lockedCells = ["role", "assetNames"];
            }
            return gridRow;
        });
        const placeholder = placeholderRow(placeholderDraft);
        // The rules mirror the existing rows: the asset cell is blocked until
        // the worker role is chosen, and the hover hint explains why.
        placeholder.lockedCells = String(placeholder.role) === "asset_worker" ? [] : ["assetNames"];
        return [...base, placeholder];
    }, [currentUserEmail, placeholderDraft, remoteCellValues, room, rows]);
    const selectedRows = useMemo(
        () => gridRows.filter((row) => selectedRowIds.includes(row.id)),
        [gridRows, selectedRowIds],
    );
    const selectedRow = selectedRows[0];
    const handleClipboardState = useGridClipboardActions(gridRef, onClipboardStateChange);

    async function commit(updates: CellUpdate[]): Promise<boolean> {
        if (updates.length === 0 || pendingCommitRef.current) return false;
        const run = (async () => {
            setIsMutationPending(true);
            try {
                for (const update of updates) {
                    await updateLogisticsUserCell(update.rowId, update.field, update.value);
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

    const runUndo = useCallback(async () => {
        try {
            // An edit that has not landed yet must reach the server first: undo
            // walks the journal, and a late PATCH would re-add the action behind it.
            if (pendingCommitRef.current) await pendingCommitRef.current;
            const result = await undoLogisticsUsers();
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
    }, [refresh, refreshUndoState]);

    const runRedo = useCallback(async () => {
        try {
            if (pendingCommitRef.current) await pendingCommitRef.current;
            const result = await redoLogisticsUsers();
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
    }, [refresh, refreshUndoState]);

    useEffect(() => {
        onUndoStateChange({
            canUndo: undoState.canUndo,
            canRedo: undoState.canRedo,
            onUndo: () => void runUndo(),
            onRedo: () => void runRedo(),
        });
    }, [onUndoStateChange, runRedo, runUndo, undoState.canRedo, undoState.canUndo]);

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

    const openDelete = useCallback(() => setDeleteOpen(true), []);

    useEffect(() => {
        const selectedActive = selectedRow?.isActive === true;
        const selectedSelf = isSelfRow(selectedRow, currentUserEmail);
        onDeleteState({
            canDelete:
                selectedRowIds.length === 1 &&
                !isMutationPending &&
                !selectedActive &&
                !selectedSelf,
            blockedReason:
                selectedRowIds.length !== 1
                    ? NO_ROW_SELECTED_REASON
                    : selectedSelf
                      ? "Нельзя удалить себя из проекта."
                      : selectedActive
                        ? "Сначала снимите доступ пользователя к проекту, затем удаляйте."
                        : null,
            onDelete: openDelete,
        });
    }, [
        currentUserEmail,
        isMutationPending,
        onDeleteState,
        openDelete,
        selectedRow,
        selectedRowIds.length,
    ]);

    const createRecord = useCallback(
        async (payload: LogisticsUserCreatePayload) => {
            if (placeholderCreatePendingRef.current) return;
            placeholderCreatePendingRef.current = true;
            setIsMutationPending(true);
            try {
                const created = await createLogisticsUser(payload);
                refresh();
                void refreshUndoState();
                toast.success("Пользователь добавлен");
                // Keep the range one cell right of the email IN THE NEW ROW.
                // A sort may have moved it: the grid resolves the id through
                // the visible source once the refreshed rows arrive.
                gridRef.current?.focusCreatedRow(String(created.id), "fullname");
                const next = initialPlaceholderDraft();
                placeholderDraftRef.current = next;
                setPlaceholderDraft(next);
            } catch (reason) {
                toast.danger("Не удалось добавить пользователя", {
                    description: errorMessage(reason),
                });
            } finally {
                placeholderCreatePendingRef.current = false;
                setIsMutationPending(false);
            }
        },
        [refresh, refreshUndoState],
    );

    // Stable identity: `onPlaceholderCommit` feeds the columns memo, so an
    // inline function would rebuild columns (and focus) on every render.
    const commitPlaceholderPatch = useCallback(
        async function (patch: Record<string, unknown>): Promise<boolean> {
            if (isMutationPending) return true;
            const next = { ...placeholderDraftRef.current, ...patch };
            // Changing the role can invalidate the already-chosen assets.
            if ("role" in patch && next.role !== "asset_worker") next.assetNames = [];
            placeholderDraftRef.current = next;
            setPlaceholderDraft(next);
            const payload = placeholderPayload(next);
            if (payload) await createRecord(payload);
            return true;
        },
        [createRecord, isMutationPending],
    );

    useEffect(() => {
        onResetState(buildGridResetState(gridRef, clearFilters));
    }, [clearFilters, onResetState]);

    if (error) {
        return <GridLoadError error={error} />;
    }
    if (rows === null) {
        return <GridLoadingSkeleton />;
    }

    return (
        <>
            <div className="grid-viewport" aria-busy={isMutationPending}>
                <GridErrorBoundary>
                    <DataGrid
                        ref={gridRef}
                        section="logisticsUsers"
                        rows={gridRows}
                        isAdmin
                        keycloakEnabled={keycloakEnabled}
                        showAssetColumn={false}
                        readOnly={isMutationPending}
                        hasBaseline={false}
                        headerPinned={headerPinned}
                        showServiceColumns={showServiceColumns}
                        onServiceColumnsChange={onServiceColumnsChange}
                        rowHeight={rowHeight}
                        fillDirection={fillDirection}
                        scrollPosition={{ form: "logistics:logisticsUsers" }}
                        assets={assetReference}
                        deliveryBases={NO_REFERENCES}
                        onCommit={commit}
                        onPlaceholderCommit={commitPlaceholderPatch}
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
                        remoteLocks={remoteLocks}
                        remotePresence={remotePresence}
                        remoteCellInfo={remoteCellInfo}
                        onAcquireLease={(keys) => room.acquireLeases(keys)}
                        onReleaseLease={(keys) => room.releaseLeases(keys)}
                    />
                </GridErrorBoundary>
                {gridRows.length === 0 ? (
                    <div className="grid-empty">В этом справочнике пока нет строк.</div>
                ) : null}
            </div>
            <DeleteRecordDialog
                isOpen={deleteOpen}
                isPending={isMutationPending}
                label={String(selectedRow?.fullname || selectedRow?.email || "")}
                count={1}
                onOpenChange={setDeleteOpen}
                onConfirm={() => {
                    const row = selectedRow;
                    if (!row) return;
                    void (async () => {
                        setIsMutationPending(true);
                        try {
                            await deleteLogisticsUser(row.id);
                            setDeleteOpen(false);
                            setSelectedRowIds([]);
                            toast.success("Запись удалена");
                        } catch (reason) {
                            toast.danger("Не удалось удалить запись", {
                                description: errorMessage(reason),
                            });
                        } finally {
                            setIsMutationPending(false);
                            refresh();
                            void refreshUndoState();
                        }
                    })();
                }}
            />
        </>
    );
}
