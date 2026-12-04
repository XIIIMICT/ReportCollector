"use client";

import { TreeDataPlugin, type TreeConfig } from "@revolist/rv-pro-trial";
import { useTheme } from "next-themes";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ProfileModal } from "@/features/raw-materials/profile-modal";
import {
    exportMappingsTable,
    getMappingsNomenclature,
    getMappingsOrgs,
    getMappingsUom,
    type MappingsDictionary,
} from "@/shared/api/mappings";

async function loadDictionary<T extends object>(
    load: () => Promise<MappingsDictionary<T>>,
): Promise<MappingsDictionary<DictionaryRow>> {
    const payload = await load();
    return {
        source: payload.source,
        rows: payload.rows.map((row) => ({ ...row }) as DictionaryRow),
    };
}
import { isProjectAdmin, type CurrentUser } from "@/shared/api/report-collector";
import type { CollabRoom } from "@/shared/collab/use-collab-room";
import { DataGrid, type DataGridHandle } from "@/shared/grid/data-grid";
import { exportFileName, type ReferenceOption } from "@/shared/grid/grid-config";
import { buildGridResetState } from "@/shared/grid/grid-reset-state";
import type { GridViewStats } from "@/shared/grid/grid-types";
import { sameGridViewStats } from "@/shared/grid/grid-view-stats";
import { SectionTabs, type WorkspaceTab } from "@/shared/grid/section-tabs";
import { useGridColumnFilters } from "@/shared/grid/use-grid-column-filters";
import { useScopedAsyncData } from "@/shared/hooks/use-scoped-async-data";
import { ActionBar, type ActionItem } from "@/shared/ui/action-bar";
import {
    NO_ROW_SELECTED_REASON,
    buildAddRowAction,
    buildClipboardActions,
    buildDeleteAction,
    buildExportAction,
    buildHistoryActions,
} from "@/shared/ui/action-items";
import { AppHeader } from "@/shared/ui/app-header";
import { ExcelExportDialog } from "@/shared/ui/excel-export-dialog";
import { FormStatus } from "@/shared/ui/form-status";
import { GridErrorBoundary } from "@/shared/ui/grid-error-boundary";
import { GridLoadingSkeleton } from "@/shared/ui/grid-loading-skeleton";
import { toGridRow, updateClipboardActions, type ClipboardActions } from "@/shared/ui/text-helpers";
import { useFullscreenPanels } from "@/shared/ui/use-fullscreen-panels";
import { useGridClipboardActions } from "@/shared/ui/use-grid-clipboard-actions";
import { useTableExport, type ExportMode } from "@/shared/ui/use-table-export";
import { useViewState } from "@/shared/ui/use-view-state";
import { ViewStrip } from "@/shared/ui/view-strip";
import { GridLoadError } from "@/shared/ui/workspace-feedback";
import { WorkspaceContent, WorkspaceFullscreenPanels } from "@/shared/ui/workspace-layout";
import { useDeleteShortcut } from "@/shared/ui/workspace-shortcuts";

import { MappingsProducersSection } from "./mappings-producers-section";
import { MappingsRowsSection } from "./mappings-rows-section";
import { MappingsUsersSection } from "./mappings-users-section";

const PROJECT_KEY = "mappings";
const NO_REFERENCES: ReferenceOption[] = [];

// The «Номенклатура» tab is one flat list whose parent links build the tree.
// Groups keep `parentId` from dict.product_groups; products point at their
// product_group_id. Everything starts expanded (maintainer decision).
const NOMENCLATURE_TREE_CONFIG: TreeConfig = {
    idField: "id",
    parentIdField: "parentId",
    rootParentId: null,
    expandAll: true,
};
// Stable identity: RevoGrid re-registers plugins when this array changes.
const NOMENCLATURE_PLUGINS = [TreeDataPlugin];

type DictionaryRow = { id: string; [key: string]: unknown };
type DictionarySection = "mappingsProductGroups" | "mappingsUom" | "mappingsOrgs";
type Tab = WorkspaceTab & {
    section: DictionarySection | "mappingsRows" | "mappingsProducers" | "mappingsUsers";
    load?: (() => Promise<MappingsDictionary<DictionaryRow>>) | undefined;
};

const TABS: readonly Tab[] = [
    {
        id: "mappingsRows",
        section: "mappingsRows",
        label: "Мэппинги номенклатурных групп",
        reportMonth: null,
        load: undefined,
    },
    {
        id: "mappingsProducers",
        section: "mappingsProducers",
        label: "Мэппинги продуктов и производителей",
        reportMonth: null,
        load: undefined,
    },
    {
        id: "mappingsProductGroups",
        section: "mappingsProductGroups",
        label: "Номенклатура",
        reportMonth: null,
        separatorBefore: true,
        load: () => loadDictionary(getMappingsNomenclature),
    },
    {
        id: "mappingsUom",
        section: "mappingsUom",
        label: "Единицы измерения",
        reportMonth: null,
        load: () => loadDictionary(getMappingsUom),
    },
    {
        id: "mappingsOrgs",
        section: "mappingsOrgs",
        label: "Активы",
        reportMonth: null,
        load: () => loadDictionary(getMappingsOrgs),
    },
    {
        id: "mappingsUsers",
        section: "mappingsUsers",
        label: "Пользователи",
        reportMonth: null,
        separatorBefore: true,
        load: undefined,
    },
];

type ExportState = {
    pending: boolean;
    rowCount: number;
    onExport: (mode: ExportMode, valuesOnly?: boolean) => void;
    cancel?: (() => void) | undefined;
};

const EMPTY_EXPORT_STATE: ExportState = { pending: false, rowCount: 0, onExport: () => {} };
const EMPTY_RESET_STATE = {
    resetColumnWidths: () => {},
    resetFiltersSorting: () => {},
};
const EMPTY_UNDO_ACTIONS = {
    canUndo: false,
    canRedo: false,
    onUndo: () => {},
    onRedo: () => {},
};

/**
 * The «Мэппинги» workspace: one collaborative main table and three read-only
 * projections of the corporate `dict` schema. The project has only the
 * administrator role in this phase, so everything is admin-only on the server;
 * a member without that role gets the placeholder below.
 */
export function MappingsWorkspace({
    currentUser,
    activeProjectKey,
    onProjectChange,
    initialSection = null,
    onSectionChange,
    supportMail,
}: {
    currentUser: CurrentUser;
    activeProjectKey: string;
    onProjectChange: (key: string) => void;
    initialSection?: string | null;
    onSectionChange?: (section: string | null) => void;
    supportMail: string;
}) {
    const [user, setUser] = useState(currentUser);
    const [profileOpen, setProfileOpen] = useState(false);
    const [selectedTabId, setSelectedTabId] = useState<string | null>(initialSection);
    const { setTheme } = useTheme();
    const {
        isFullscreen,
        isFullscreenPending,
        setFullscreenMode,
        setToolbarControlOpen,
        revealClass,
    } = useFullscreenPanels();
    const [gridStats, setGridStats] = useState<GridViewStats | null>(null);
    const [selectionLabel, setSelectionLabel] = useState<string | null>(null);
    const [selectionDetail, setSelectionDetail] = useState<string | null>(null);
    const [clipboardState, setClipboardState] = useState<ClipboardActions>({
        canCopy: false,
        canPaste: false,
        onCopy: () => {},
        onPaste: () => {},
    });
    const [gridResetState, setGridResetState] = useState(EMPTY_RESET_STATE);
    const [undoActions, setUndoActions] = useState(EMPTY_UNDO_ACTIONS);
    const [exportState, setExportState] = useState<ExportState>(EMPTY_EXPORT_STATE);
    const [sectionRoom, setSectionRoom] = useState<CollabRoom | null>(null);
    const [deleteState, setDeleteState] = useState<{
        canDelete: boolean;
        blockedReason: string | null;
        onDelete: () => void;
    }>({ canDelete: false, blockedReason: null, onDelete: () => {} });
    const [userCreateState, setUserCreateState] = useState<{
        canCreate: boolean;
        onCreate: () => void;
    }>({ canCreate: false, onCreate: () => {} });
    const {
        headerPinned,
        rowHeight,
        setHeaderPinned,
        setRowHeight,
        resetRowHeight,
        showServiceColumns,
        setShowServiceColumns,
    } = useViewState(PROJECT_KEY);

    const projects = user.access ?? [];
    const isAdmin = isProjectAdmin(projects.find((project) => project.key === PROJECT_KEY));
    const visibleTabs = isAdmin ? TABS : [];

    useEffect(() => {
        const first = visibleTabs[0];
        if (first && (selectedTabId === null || !visibleTabs.some((t) => t.id === selectedTabId))) {
            setSelectedTabId(first.id);
            onSectionChange?.(first.id);
        }
    }, [onSectionChange, selectedTabId, visibleTabs]);
    useEffect(() => {
        if (initialSection && visibleTabs.some((t) => t.id === initialSection)) {
            setSelectedTabId(initialSection);
        }
    }, [initialSection, visibleTabs]);
    useEffect(() => {
        setSelectionLabel(null);
        setSelectionDetail(null);
    }, [selectedTabId]);

    const savedThemeAtMountRef = useRef(user.theme);
    const setThemeAtMountRef = useRef(setTheme);
    useEffect(() => {
        setThemeAtMountRef.current(savedThemeAtMountRef.current);
    }, []);

    const selectedTab = visibleTabs.find((t) => t.id === selectedTabId) ?? visibleTabs[0] ?? null;
    const isRowsTab = selectedTab?.section === "mappingsRows";
    const isProducersTab = selectedTab?.section === "mappingsProducers";
    const isEditableMappingTab = isRowsTab || isProducersTab;
    const isUsersTab = selectedTab?.section === "mappingsUsers";
    useDeleteShortcut(isEditableMappingTab && deleteState.canDelete, deleteState.onDelete);

    const handleGridStats = useCallback((stats: GridViewStats) => {
        setGridStats((current) => (sameGridViewStats(current, stats) ? current : stats));
    }, []);
    const handleClipboardState = useCallback(
        (next: ClipboardActions) => updateClipboardActions(setClipboardState, next),
        [],
    );
    const handleStripReset = useCallback(
        (scope: "columnWidths" | "filtersSorting") => {
            if (scope === "columnWidths") gridResetState.resetColumnWidths();
            else void gridResetState.resetFiltersSorting();
        },
        [gridResetState],
    );

    const header = (
        <AppHeader
            user={user}
            projects={projects}
            activeProjectKey={activeProjectKey}
            onProjectChange={onProjectChange}
            onOpenProfile={() => setProfileOpen(true)}
            supportMail={supportMail}
        />
    );

    const actionItems: ActionItem[] = [
        ...buildClipboardActions({
            show: true,
            disabled: isFullscreenPending,
            canCopy: clipboardState.canCopy,
            canPaste: clipboardState.canPaste,
            onCopy: clipboardState.onCopy,
            onPaste: clipboardState.onPaste,
        }),
        ...buildHistoryActions({
            show: isEditableMappingTab || isUsersTab,
            offline: false,
            canUndo: undoActions.canUndo,
            canRedo: undoActions.canRedo,
            onUndo: undoActions.onUndo,
            onRedo: undoActions.onRedo,
        }),
        ...buildAddRowAction({
            show: isUsersTab,
            label: "Добавить пользователя",
            disabled: isFullscreenPending || !userCreateState.canCreate,
            onAdd: userCreateState.onCreate,
        }),
        ...buildDeleteAction({
            show: isEditableMappingTab || isUsersTab,
            label: "Удалить запись",
            disabled: !deleteState.canDelete || isFullscreenPending,
            blockedReason: deleteState.canDelete
                ? null
                : (deleteState.blockedReason ?? NO_ROW_SELECTED_REASON),
            onDelete: deleteState.onDelete,
            shortcut: { key: "Del", aria: "Control+Delete" },
        }),
        buildExportAction({
            pending: exportState.pending,
            disabled: exportState.pending || isFullscreenPending,
            rowCount: exportState.rowCount,
            onPress: () => setExportDialogOpen(true),
            onCancel: exportState.cancel,
        }),
    ];

    const [exportDialogOpen, setExportDialogOpen] = useState(false);
    const toolbar = (
        // Stacked, like every other workspace: the row must span the full card
        // width so the tabs grow into the free space and «Вид таблицы» stays at
        // the RIGHT edge. A plain `.table-toolbar` sizes its row to content.
        <div className="table-toolbar table-toolbar--stacked">
            <div className="table-toolbar__row">
                <div className="table-toolbar__controls">
                    <SectionTabs
                        tabs={visibleTabs}
                        value={selectedTab?.id ?? ""}
                        onChange={(tab) => {
                            if (tab.id === selectedTabId) return;
                            setSelectedTabId(tab.id);
                            onSectionChange?.(tab.id);
                            setGridResetState(EMPTY_RESET_STATE);
                            setUndoActions(EMPTY_UNDO_ACTIONS);
                        }}
                    />
                </div>
                <ViewStrip
                    headerPinned={headerPinned}
                    onHeaderPinnedChange={setHeaderPinned}
                    rowHeight={rowHeight}
                    onRowHeightChange={setRowHeight}
                    onResetRowHeight={resetRowHeight}
                    onReset={handleStripReset}
                    columnResetLabel="Сбросить ширину столбцов"
                    isFullscreen={isFullscreen}
                    isFullscreenPending={isFullscreenPending}
                    onToggleFullscreen={() => void setFullscreenMode(!isFullscreen)}
                    onDropdownOpenChange={setToolbarControlOpen}
                />
            </div>
        </div>
    );

    const footer = (
        <div className="table-footer">
            <div className="table-footer__status">
                <FormStatus
                    room={sectionRoom}
                    selectionLabel={selectionLabel}
                    selectionDetail={selectionDetail}
                    gridStats={gridStats}
                />
            </div>
            <ActionBar items={actionItems} onDropdownOpenChange={setToolbarControlOpen} />
            <ExcelExportDialog
                hasFormulas={false}
                isOpen={exportDialogOpen}
                onOpenChange={setExportDialogOpen}
                onConfirm={(options) =>
                    void exportState.onExport(
                        options.useFilters ? "visible" : "all",
                        options.valuesOnly,
                    )
                }
            />
        </div>
    );

    if (!isAdmin) {
        return (
            <main className="app-shell">
                {header}
                <div className="app-body">
                    <section className="workspace">
                        <div className="project-placeholder">
                            <p className="text-muted">
                                В «Мэппингах» пока доступна только роль администратора.
                            </p>
                        </div>
                    </section>
                </div>
                <ProfileModal
                    isOpen={profileOpen}
                    user={user}
                    onOpenChange={setProfileOpen}
                    onProfileSaved={setUser}
                />
            </main>
        );
    }

    return (
        <main className={isFullscreen ? "app-shell app-shell--fullscreen" : "app-shell"}>
            {header}
            <WorkspaceContent toolbar={toolbar} footer={footer}>
                {selectedTab ? (
                    isUsersTab ? (
                        <MappingsUsersSection
                            currentUserEmail={user.email ?? ""}
                            headerPinned={headerPinned}
                            rowHeight={rowHeight}
                            showServiceColumns={showServiceColumns}
                            onServiceColumnsChange={setShowServiceColumns}
                            onGridStatsChange={handleGridStats}
                            onSelectionLabelChange={setSelectionLabel}
                            onSelectionDetailChange={setSelectionDetail}
                            onClipboardStateChange={handleClipboardState}
                            onResetState={setGridResetState}
                            onUndoStateChange={setUndoActions}
                            onDeleteState={setDeleteState}
                            onUserCreateState={setUserCreateState}
                            onExportState={setExportState}
                            onRoomChange={setSectionRoom}
                        />
                    ) : isProducersTab ? (
                        <MappingsProducersSection
                            headerPinned={headerPinned}
                            rowHeight={rowHeight}
                            showServiceColumns={showServiceColumns}
                            onServiceColumnsChange={setShowServiceColumns}
                            onGridStatsChange={handleGridStats}
                            onSelectionLabelChange={setSelectionLabel}
                            onSelectionDetailChange={setSelectionDetail}
                            onClipboardStateChange={handleClipboardState}
                            onResetState={setGridResetState}
                            onUndoStateChange={setUndoActions}
                            onDeleteState={setDeleteState}
                            onExportState={setExportState}
                            onRoomChange={setSectionRoom}
                        />
                    ) : isRowsTab ? (
                        <MappingsRowsSection
                            headerPinned={headerPinned}
                            rowHeight={rowHeight}
                            showServiceColumns={showServiceColumns}
                            onServiceColumnsChange={setShowServiceColumns}
                            onGridStatsChange={handleGridStats}
                            onSelectionLabelChange={setSelectionLabel}
                            onSelectionDetailChange={setSelectionDetail}
                            onClipboardStateChange={handleClipboardState}
                            onResetState={setGridResetState}
                            onUndoStateChange={setUndoActions}
                            onDeleteState={setDeleteState}
                            onExportState={setExportState}
                            onRoomChange={setSectionRoom}
                        />
                    ) : (
                        <MappingsDictionarySection
                            key={selectedTab.id}
                            section={selectedTab.section as DictionarySection}
                            load={
                                selectedTab.load ??
                                (async () => ({ source: "external" as const, rows: [] }))
                            }
                            headerPinned={headerPinned}
                            rowHeight={rowHeight}
                            onGridStatsChange={handleGridStats}
                            onSelectionLabelChange={setSelectionLabel}
                            onSelectionDetailChange={setSelectionDetail}
                            onClipboardStateChange={handleClipboardState}
                            onResetState={setGridResetState}
                            onExportState={setExportState}
                        />
                    )
                ) : null}
            </WorkspaceContent>
            <WorkspaceFullscreenPanels
                visible={isFullscreen && !isFullscreenPending}
                revealClass={revealClass}
                header={header}
                toolbar={toolbar}
                footer={footer}
            />
            <ProfileModal
                isOpen={profileOpen}
                user={user}
                onOpenChange={setProfileOpen}
                onProfileSaved={setUser}
            />
        </main>
    );
}

function MappingsDictionarySection({
    section,
    load,
    headerPinned,
    rowHeight,
    onGridStatsChange,
    onSelectionLabelChange,
    onSelectionDetailChange,
    onClipboardStateChange,
    onResetState,
    onExportState,
}: {
    section: DictionarySection;
    load: () => Promise<MappingsDictionary<DictionaryRow>>;
    headerPinned: boolean;
    rowHeight: number;
    onGridStatsChange: (stats: GridViewStats) => void;
    onSelectionLabelChange: (label: string | null) => void;
    onSelectionDetailChange: (detail: string | null) => void;
    onClipboardStateChange: (state: ClipboardActions) => void;
    onResetState: (state: {
        resetColumnWidths: () => void;
        resetFiltersSorting: () => void;
    }) => void;
    onExportState: (state: ExportState) => void;
}) {
    const gridRef = useRef<DataGridHandle>(null);
    const [sorted, setSorted] = useState(false);
    const { filters, setFilters, clearFilters } = useGridColumnFilters(PROJECT_KEY, section);
    const { data, error, loading, loadedScope } = useScopedAsyncData(section, load, [
        load,
        section,
    ]);
    const handleClipboard = useGridClipboardActions(gridRef, onClipboardStateChange);
    const {
        pending: exportPending,
        exportTable,
        cancel: cancelExport,
    } = useTableExport({
        gridRef,
        fileName: () => exportFileName(section, null),
        request: (view, fileName) =>
            exportMappingsTable({
                section,
                headerPinned,
                columns: view.columns,
                rowIds: view.rowIds,
                fileName,
            }),
    });

    const rows = useMemo(() => data?.rows ?? [], [data]);
    // The tree plugin trims collapsed descendants; RevoGrid would then renumber
    // the visible rows. Keep the original source number on each row so the
    // «№» column still identifies the same record after a collapse.
    const gridRows = useMemo(
        () => rows.map((row, index) => ({ ...toGridRow(row), __sourceRowNumber: index + 1 })),
        [rows],
    );
    const source = data?.source ?? "external";
    const scopeStale = loading || loadedScope !== section;
    void sorted; // the dictionaries have no merges; sorting still changes the view

    useEffect(() => {
        onExportState({
            pending: exportPending,
            rowCount: rows.length,
            onExport: exportTable,
            cancel: cancelExport,
        });
    }, [cancelExport, exportPending, exportTable, onExportState, rows.length]);
    useEffect(() => {
        onResetState(buildGridResetState(gridRef, clearFilters));
    }, [clearFilters, onResetState]);

    if (error) return <GridLoadError error={error} />;
    if (scopeStale) return <GridLoadingSkeleton />;

    return (
        <>
            {source === "fallback" ? (
                <div className="grid-source-warning" role="status">
                    Внешний справочник недоступен — показаны демонстрационные значения.
                </div>
            ) : null}
            <div className="grid-viewport">
                <GridErrorBoundary>
                    <DataGrid
                        ref={gridRef}
                        section={section}
                        rows={gridRows}
                        isAdmin
                        showAssetColumn={false}
                        readOnly
                        hasBaseline={false}
                        headerPinned={headerPinned}
                        showServiceColumns={false}
                        rowHeight={rowHeight}
                        scrollPosition={{ form: `${PROJECT_KEY}:${section}` }}
                        assets={NO_REFERENCES}
                        deliveryBases={NO_REFERENCES}
                        plugins={
                            section === "mappingsProductGroups" ? NOMENCLATURE_PLUGINS : undefined
                        }
                        treeConfig={
                            section === "mappingsProductGroups"
                                ? NOMENCLATURE_TREE_CONFIG
                                : undefined
                        }
                        onCommit={async () => false}
                        onPlaceholderCommit={async () => false}
                        onSelectedRowsChange={() => {}}
                        onValidationError={() => {}}
                        onViewStatsChange={onGridStatsChange}
                        onClipboardStateChange={handleClipboard}
                        onSelectionChange={(selection) => {
                            onSelectionLabelChange(selection.label ?? null);
                            onSelectionDetailChange(selection.detail ?? null);
                        }}
                        filters={filters}
                        onFiltersChange={setFilters}
                        onSortingChange={setSorted}
                    />
                </GridErrorBoundary>
                {gridRows.length === 0 ? (
                    <div className="grid-empty">В этом справочнике пока нет строк.</div>
                ) : null}
            </div>
        </>
    );
}
