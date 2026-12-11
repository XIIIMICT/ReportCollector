"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type ComponentProps } from "react";

import {
    reportDescriptors,
    reportRows,
    type LogisticsReportPeriod,
} from "@/features/logistics/logistics-rates-report-model";
import type { LogisticsRatesSection } from "@/features/logistics/logistics-rates-section";
import { requestJson } from "@/shared/api/api-error";
import { exportLogisticsTable } from "@/shared/api/logistics";
import { useCollabRoom } from "@/shared/collab/use-collab-room";
import { DataGrid, type DataGridHandle } from "@/shared/grid/data-grid";
import type { GridRow, ReferenceOption } from "@/shared/grid/grid-config";
import { buildGridResetState } from "@/shared/grid/grid-reset-state";
import { useGridColumnFilters } from "@/shared/grid/use-grid-column-filters";
import { useScopedAsyncData } from "@/shared/hooks/use-scoped-async-data";
import { GridErrorBoundary } from "@/shared/ui/grid-error-boundary";
import { GridLoadingSkeleton } from "@/shared/ui/grid-loading-skeleton";
import { gridWarningHandlers } from "@/shared/ui/grid-warnings";
import { publishSelection } from "@/shared/ui/text-helpers";
import { useGridClipboardActions } from "@/shared/ui/use-grid-clipboard-actions";
import { useTableExport } from "@/shared/ui/use-table-export";
import { GridLoadError } from "@/shared/ui/workspace-feedback";

type Props = Omit<
    ComponentProps<typeof LogisticsRatesSection>,
    "month" | "year" | "onUsdRateChange"
> & {
    startMonth: number;
    startYear: number;
    endMonth: number;
    endYear: number;
};

const EMPTY_ROWS: GridRow[] = [];
const EMPTY_REFS: ReferenceOption[] = [];
const warnings = gridWarningHandlers({ lockedVerb: "редактирует" });
const neverCommit = async () => false;
const noSelection = () => {};

function monthDate(year: number, month: number): string {
    return `${year}-${String(month).padStart(2, "0")}-01`;
}

function PeriodSubscription({ period, refresh }: { period: string; refresh: () => void }) {
    useCollabRoom({
        projectKey: "logistics",
        section: "logisticsRates",
        reportMonth: period,
        enabled: true,
        onCellChanged: refresh,
        onRowsChanged: refresh,
        onReconnect: refresh,
    });
    return null;
}

export function LogisticsRatesReportSection({
    startMonth,
    startYear,
    endMonth,
    endYear,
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
    onRoomChange,
}: Props) {
    const start = monthDate(startYear, startMonth);
    const end = monthDate(endYear, endMonth);
    const scope = `${start}:${end}`;
    const [reloadKey, setReloadKey] = useState(0);
    const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
    const gridRef = useRef<DataGridHandle>(null);
    const refresh = useCallback(() => {
        if (timer.current !== null) clearTimeout(timer.current);
        timer.current = setTimeout(() => {
            timer.current = null;
            setReloadKey((value) => value + 1);
        }, 100);
    }, []);
    useEffect(
        () => () => {
            if (timer.current !== null) clearTimeout(timer.current);
        },
        [],
    );
    const loader = useCallback(
        () =>
            requestJson<{ periods: LogisticsReportPeriod[] }>(
                `/api/logistics/rates/report?start=${start}&end=${end}`,
            ),
        [start, end],
    );
    const { data, error, loadedScope } = useScopedAsyncData(scope, loader, [
        scope,
        loader,
        reloadKey,
    ]);
    const stale = loadedScope !== scope;
    const periods = data?.periods ?? [];
    const descriptors = useMemo(
        () => reportDescriptors(periods.map((period) => period.periodDate)),
        [periods],
    );
    const rows = useMemo(() => reportRows(periods), [periods]);
    const { filters, setFilters, clearFilters } = useGridColumnFilters(
        "logistics",
        "logisticsRatesReport",
    );
    const room = useCollabRoom({
        projectKey: "logistics",
        section: "logisticsRates",
        reportMonth: end,
        enabled: true,
        onCellChanged: refresh,
        onRowsChanged: refresh,
        onReconnect: refresh,
    });
    useEffect(() => {
        onRoomChange(room);
        return () => onRoomChange(null);
    }, [onRoomChange, room]);
    useEffect(() => {
        onResetState(buildGridResetState(gridRef, clearFilters));
    }, [clearFilters, onResetState]);
    useEffect(() => {
        onUndoStateChange({
            canUndo: false,
            canRedo: false,
            onUndo: noSelection,
            onRedo: noSelection,
        });
        onDeleteState({ canDelete: false, blockedReason: null, onDelete: noSelection });
    }, [onUndoStateChange, onDeleteState]);
    const {
        pending: exportPending,
        exportTable,
        cancel: cancelExport,
    } = useTableExport({
        gridRef,
        fileName: () => `logistics-rates-${start}-${end}.xlsx`,
        request: (view, fileName) =>
            exportLogisticsTable({
                section: "logisticsRates",
                start,
                end,
                headerPinned,
                columns: view.columns,
                rowIds: view.rowIds,
                fileName,
                valuesOnly: true,
            }),
    });
    useEffect(() => {
        onExportState({
            pending: exportPending,
            rowCount: stale ? 0 : rows.length,
            onExport: exportTable,
            cancel: cancelExport,
        });
    }, [onExportState, exportPending, stale, rows.length, exportTable, cancelExport]);
    const clipboard = useGridClipboardActions(gridRef, onClipboardStateChange);
    const onSelection = useCallback(
        (selection: { label: string | null; cellKeys: string[]; detail?: string | null }) => {
            publishSelection({
                selection,
                room,
                onLabel: onSelectionLabelChange,
                onDetail: onSelectionDetailChange,
            });
        },
        [room, onSelectionLabelChange, onSelectionDetailChange],
    );

    if (error) return <GridLoadError error={error} />;
    if (data === null) return <GridLoadingSkeleton />;
    return (
        <div className="grid-viewport" aria-busy={stale}>
            {periods
                .filter((period) => period.periodDate !== end)
                .map((period) => (
                    <PeriodSubscription
                        key={period.periodDate}
                        period={period.periodDate}
                        refresh={refresh}
                    />
                ))}
            <GridErrorBoundary>
                <DataGrid
                    ref={gridRef}
                    section="logisticsRates"
                    namespace="logistics:logisticsRatesReport"
                    rows={stale ? EMPTY_ROWS : rows}
                    isAdmin={role === "admin"}
                    readOnly
                    showAssetColumn={false}
                    hasBaseline={false}
                    headerPinned={headerPinned}
                    showServiceColumns={showServiceColumns}
                    onServiceColumnsChange={onServiceColumnsChange}
                    rowHeight={rowHeight}
                    fillDirection={fillDirection}
                    assets={EMPTY_REFS}
                    deliveryBases={EMPTY_REFS}
                    columnDescriptors={descriptors}
                    onCommit={neverCommit}
                    onPlaceholderCommit={neverCommit}
                    onSelectedRowsChange={noSelection}
                    onValidationError={warnings.onValidationError}
                    onViewStatsChange={onGridStatsChange}
                    onClipboardStateChange={clipboard}
                    onSelectionChange={onSelection}
                    filters={filters}
                    onFiltersChange={setFilters}
                />
            </GridErrorBoundary>
        </div>
    );
}
