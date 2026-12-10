"use client";

import type { GridPlugin } from "@revolist/revogrid";
import type { MergeData, TreeConfig } from "@revolist/rv-pro-trial";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { DataGrid, type DataGridHandle } from "@/shared/grid/data-grid";
import { type ReferenceOption, exportFileName } from "@/shared/grid/grid-config";
import { type ExportColumn, type GridRow, type SectionId } from "@/shared/grid/grid-config-types";
import { buildGridResetState } from "@/shared/grid/grid-reset-state";
import type { GridViewStats } from "@/shared/grid/grid-types";
import {
    buildTreeRowNumbers,
    sortRowsBySorting,
    type RowSortLevel,
} from "@/shared/grid/tree-row-numbering";
import { useGridColumnFilters } from "@/shared/grid/use-grid-column-filters";
import { useScopedAsyncData } from "@/shared/hooks/use-scoped-async-data";
import type { ColumnFilter } from "@/shared/ui/column-filter-facets";
import { GridErrorBoundary } from "@/shared/ui/grid-error-boundary";
import { GridLoadingSkeleton } from "@/shared/ui/grid-loading-skeleton";
import { toGridRow, type ClipboardActions } from "@/shared/ui/text-helpers";
import { useGridClipboardActions } from "@/shared/ui/use-grid-clipboard-actions";
import { useTableExport, type ExportMode } from "@/shared/ui/use-table-export";
import type { FillDirection } from "@/shared/ui/use-view-state";
import { GridLoadError } from "@/shared/ui/workspace-feedback";

/** The shape shared by the logistics and mappings dictionary projections. */
export type ReadonlyDictionaryRow = { id: string };
export type ReadonlyDictionaryData<Row extends ReadonlyDictionaryRow> = {
    source: "external" | "fallback";
    rows: Row[];
};

/** What a dictionary section reports so the workspace can render the export action. */
export type ReadonlyDictionaryExportState = {
    pending: boolean;
    rowCount: number;
    onExport: (mode: ExportMode, valuesOnly?: boolean) => void;
    cancel?: (() => void) | undefined;
};

export type ReadonlyDictionaryResetState = {
    resetColumnWidths: () => void;
    resetFiltersSorting: () => void;
};

type ExportFileResult =
    | Blob
    | { fileUrl: string; jobsBaseUrl: string; job: { id: string; fileName: string } };

export type ReadonlyDictionaryExportView = {
    columns: ExportColumn[];
    rowIds: string[] | null;
    mergeRows: boolean;
    valuesOnly: boolean;
};

/** One stable empty list: a fresh `[]` would rebuild the grid columns. */
const NO_REFERENCES: ReferenceOption[] = [];
const NO_PLUGINS: GridPlugin[] = [];
const NO_MERGES: MergeData[] = [];
const DEFAULT_TO_GRID_ROW = (row: ReadonlyDictionaryRow): GridRow => toGridRow(row);
const NO_OP = () => {};
const NEVER_COMMIT = async (): Promise<boolean> => false;

export type ReadonlyDictionarySectionProps<Row extends ReadonlyDictionaryRow> = {
    projectKey: string;
    section: SectionId;
    load: () => Promise<ReadonlyDictionaryData<Row>>;
    headerPinned: boolean;
    rowHeight: number;
    fillDirection?: FillDirection | undefined;
    /** Project-specific row decoration, e.g. a stable source number for a tree. */
    toGridRow?: (row: Row, index: number) => GridRow;
    /** Project-specific plugins, e.g. TreeDataPlugin. Stable identity is required. */
    plugins?: GridPlugin[] | undefined;
    /** Plugins registered only while merge ranges are non-empty (logistics). */
    mergePlugins?: GridPlugin[] | undefined;
    treeConfig?: TreeConfig | undefined;
    treeExpanded?: boolean | undefined;
    /** Initial client-side header filter used only when nothing is remembered. */
    defaultFilters?: Record<string, ColumnFilter> | undefined;
    /** Sorting used only until the operator sorts a column themselves. */
    defaultSorting?: ReadonlyArray<{ prop: string; order: "asc" | "desc" }> | undefined;
    /**
     * Build merge ranges over the loaded rows, e.g. the logistics grouped
     * tables. Rebuilt only when the rows, filters or sorting actually change.
     */
    buildCellMerge?:
        | ((args: {
              rows: readonly Row[];
              filters: Record<string, unknown>;
              sortingActive: boolean;
          }) => MergeData[])
        | undefined;
    onSortingChange?: ((active: boolean) => void) | undefined;
    onGridStatsChange: (stats: GridViewStats) => void;
    onSelectionLabelChange: (label: string | null) => void;
    onSelectionDetailChange: (detail: string | null) => void;
    onClipboardStateChange: (state: ClipboardActions) => void;
    onResetState: (state: ReadonlyDictionaryResetState) => void;
    onExportState: (state: ReadonlyDictionaryExportState) => void;
    /** Builds the export request; receives the already mode-resolved view. */
    requestExport: (
        view: ReadonlyDictionaryExportView,
        fileName: string,
        signal?: AbortSignal,
    ) => Promise<ExportFileResult>;
};

/**
 * Shared read-only dictionary tab: scoped load, column filters, export, grid
 * feedback and the common DataGrid contract. Each project supplies only its
 * differences — row decoration, plugins/merges and the export endpoint.
 */
export function ReadonlyDictionarySection<Row extends ReadonlyDictionaryRow>({
    projectKey,
    section,
    load,
    headerPinned,
    rowHeight,
    fillDirection,
    toGridRow: decorateRow = DEFAULT_TO_GRID_ROW,
    plugins,
    mergePlugins,
    treeConfig,
    treeExpanded,
    defaultFilters,
    defaultSorting,
    buildCellMerge,
    onSortingChange,
    onGridStatsChange,
    onSelectionLabelChange,
    onSelectionDetailChange,
    onClipboardStateChange,
    onResetState,
    onExportState,
    requestExport,
}: ReadonlyDictionarySectionProps<Row>) {
    const gridRef = useRef<DataGridHandle>(null);
    const [sortingActive, setSortingActive] = useState(false);
    const [sortingColumns, setSortingColumns] = useState<readonly RowSortLevel[]>([]);
    const handleSortingColumnsChange = useCallback((columns: readonly RowSortLevel[]) => {
        setSortingColumns(columns);
    }, []);
    const { filters, setFilters, clearFilters } = useGridColumnFilters(
        projectKey,
        section,
        defaultFilters,
    );
    const { data, error, loading, loadedScope } = useScopedAsyncData(section, load, [
        load,
        section,
    ]);
    const handleClipboardState = useGridClipboardActions(gridRef, onClipboardStateChange);
    const {
        pending: exportPending,
        exportTable,
        cancel: cancelExport,
    } = useTableExport({
        gridRef,
        fileName: () => exportFileName(section, null),
        request: (view, fileName, signal) => requestExport(view, fileName, signal),
    });

    const rows = useMemo(() => data?.rows ?? [], [data]);
    // The numbers must follow the order the operator sees, not the order the
    // server happened to return. Sorting here (with the active levels reported
    // by DataGrid) and walking the parent links gives every row its place in
    // the tree; collapsed descendants simply leave a gap in the sequence.
    const orderedRows = useMemo(
        () => sortRowsBySorting(rows, sortingColumns),
        [rows, sortingColumns],
    );
    const rowNumbers = useMemo(
        () => buildTreeRowNumbers(orderedRows as Array<{ id: string; parentId?: string | null }>),
        [orderedRows],
    );
    const gridRows = useMemo(
        () =>
            orderedRows.map((row, index) =>
                decorateRow(row, (rowNumbers.get(row.id) ?? index + 1) - 1),
            ),
        [orderedRows, decorateRow, rowNumbers],
    );
    const cellMerge = useMemo(
        () => buildCellMerge?.({ rows, filters, sortingActive }) ?? NO_MERGES,
        [buildCellMerge, rows, filters, sortingActive],
    );
    const handleSortingChange = useCallback(
        (active: boolean) => {
            setSortingActive(active);
            onSortingChange?.(active);
        },
        [onSortingChange],
    );
    const source = data?.source ?? "external";
    const scopeStale = loading || loadedScope !== section;

    useEffect(() => {
        onExportState({
            pending: exportPending,
            rowCount: rows.length,
            onExport: exportTable,
            cancel: cancelExport,
        });
    }, [exportPending, exportTable, cancelExport, onExportState, rows.length]);

    useEffect(() => {
        onResetState(buildGridResetState(gridRef, clearFilters));
    }, [clearFilters, onResetState]);

    if (error) {
        return <GridLoadError error={error} />;
    }
    if (scopeStale) {
        return <GridLoadingSkeleton />;
    }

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
                        fillDirection={fillDirection}
                        scrollPosition={{ form: `${projectKey}:${section}` }}
                        assets={NO_REFERENCES}
                        deliveryBases={NO_REFERENCES}
                        plugins={
                            plugins ??
                            (cellMerge.length > 0 ? mergePlugins : undefined) ??
                            NO_PLUGINS
                        }
                        treeConfig={treeConfig}
                        treeExpanded={treeExpanded}
                        cellMerge={cellMerge}
                        onCommit={NEVER_COMMIT}
                        onPlaceholderCommit={NEVER_COMMIT}
                        onSelectedRowsChange={NO_OP}
                        onValidationError={NO_OP}
                        onViewStatsChange={onGridStatsChange}
                        onClipboardStateChange={handleClipboardState}
                        onSelectionChange={(selection) => {
                            onSelectionLabelChange(selection.label ?? null);
                            onSelectionDetailChange(selection.detail ?? null);
                        }}
                        filters={filters}
                        onFiltersChange={setFilters}
                        defaultSorting={defaultSorting}
                        onSortingColumnsChange={handleSortingColumnsChange}
                        onSortingChange={handleSortingChange}
                    />
                </GridErrorBoundary>
                {gridRows.length === 0 ? (
                    <div className="grid-empty">В этом справочнике пока нет строк.</div>
                ) : null}
            </div>
        </>
    );
}
