"use client";

import { Input, Separator, Switch } from "@heroui/react";
import { CellMergePlugin, TreeDataPlugin, type TreeConfig } from "@revolist/rv-pro-trial";
import { useCallback, useEffect, useMemo, useState } from "react";

import {
    districtMerges,
    transportTypeMerges,
    countryMarketMerges,
} from "@/features/logistics/logistics-merge";
import { LogisticsRatesSection } from "@/features/logistics/logistics-rates-section";
import { LogisticsUsersSection } from "@/features/logistics/logistics-users-section";
import { ProfileModal } from "@/features/raw-materials/profile-modal";
import { type AuthConfig, getAuthConfig } from "@/shared/api/auth-config";
import {
    exportLogisticsTable,
    getLogisticsCountries,
    getLogisticsNomenclature,
    getLogisticsOrgs,
    getLogisticsRatePeriods,
    getLogisticsRegions,
    getLogisticsRoutePoints,
    getLogisticsTransportTypes,
    type LogisticsCountryRow,
    type LogisticsDictionary,
    type LogisticsNomenclatureRow,
    type LogisticsOrgRow,
    type LogisticsRegionRow,
    type LogisticsRole,
    type LogisticsRoutePointRow,
    type LogisticsSectionId,
    type LogisticsTransportRow,
} from "@/shared/api/logistics";
import { isProjectAdmin, type CurrentUser } from "@/shared/api/report-collector";
import type { CollabRoom } from "@/shared/collab/use-collab-room";
import type { GridViewStats } from "@/shared/grid/grid-types";
import { sameGridViewStats } from "@/shared/grid/grid-view-stats";
import { SectionTabs, type WorkspaceTab } from "@/shared/grid/section-tabs";
import { useApplySavedThemeOnMount } from "@/shared/hooks/use-apply-saved-theme";
import { useAsyncData } from "@/shared/hooks/use-async-data";
import { useMediaQuery } from "@/shared/hooks/use-media-query";
import { ActionBar, type ActionItem } from "@/shared/ui/action-bar";
import {
    NO_ROW_SELECTED_REASON,
    buildClipboardActions,
    buildDeleteAction,
    buildExportAction,
    buildHistoryActions,
} from "@/shared/ui/action-items";
import { AppHeader } from "@/shared/ui/app-header";
import type { ColumnFilter } from "@/shared/ui/column-filter-facets";
import { ExcelExportDialog } from "@/shared/ui/excel-export-dialog";
import { FormStatus } from "@/shared/ui/form-status";
import { MONTH_OPTIONS } from "@/shared/ui/month-options";
import {
    ReadonlyDictionarySection,
    type ReadonlyDictionaryExportState,
    type ReadonlyDictionaryExportView,
} from "@/shared/ui/readonly-dictionary-section";
import { SmartSelect } from "@/shared/ui/smart-select";
import { toGridRow, updateClipboardActions, type ClipboardActions } from "@/shared/ui/text-helpers";
import { ToolbarFilters } from "@/shared/ui/toolbar-filters";
import { useFullscreenPanels } from "@/shared/ui/use-fullscreen-panels";
import { readToolbarFilters, useToolbarFilters } from "@/shared/ui/use-toolbar-filters";
import { useTreeExpansion } from "@/shared/ui/use-tree-expansion";
import { type FillDirection, useViewState } from "@/shared/ui/use-view-state";
import { ViewStrip } from "@/shared/ui/view-strip";
import { WorkspaceContent, WorkspaceFullscreenPanels } from "@/shared/ui/workspace-layout";
import { useDeleteShortcut, useUndoRedoShortcuts } from "@/shared/ui/workspace-shortcuts";

import { LogisticsRatesReportSection } from "./logistics-rates-report-section";

type LogisticsExportState = ReadonlyDictionaryExportState;

const EMPTY_EXPORT_STATE: LogisticsExportState = {
    pending: false,
    rowCount: 0,
    onExport: () => {},
};

/**
 * The «Логистика» workspace.
 *
 * Its dictionaries are READ-ONLY projections of the corporate `dict` schema:
 * countries, transport types with their vehicle types, and organization
 * prefixes. The project currently has only the administrator role, so the
 * whole workspace is admin-only. Nothing here edits, journals or exports the
 * dictionaries — the data belongs to another system.
 *
 * The transport dictionary is rendered as a grouped table: consecutive rows of
 * one transport type merge the type cell, exactly like the «Продуктовые
 * позиции» matrix in «КППК» merges a product over its assets. A user sorting
 * breaks the groups, so the merge is disabled while sorting is active.
 */

const LOGISTICS_PROJECT_KEY = "logistics";

// The «Номенклатура» tab is the same flat parent-linked tree as in «Мэппинги».
const NOMENCLATURE_TREE_CONFIG: TreeConfig = {
    idField: "id",
    parentIdField: "parentId",
    rootParentId: null,
    expandAll: true,
};
// Stable identity: RevoGrid re-registers plugins when this array changes.
const NOMENCLATURE_PLUGINS = [TreeDataPlugin];
// The nomenclature opens on the computed direct-child count. Stable identity:
// a fresh array would rebuild DataGrid's default-sorting memo on every render.
const CHILD_COUNT_SORTING = [{ prop: "childCount", order: "asc" }] as const;
// The tab opens on nomenclature GROUPS only. This is an ordinary client-side
// header filter (the grid narrows its source in DataGrid) — no server request.
// The operator can clear or change it like any other column filter.
const NOMENCLATURE_GROUPS_ONLY: Record<string, ColumnFilter> = {
    itemType: { column: "itemType", values: ["Группа"], includeNulls: false },
};
// The tree plugin trims collapsed descendants; keep the original source number
// on each row so «№» still identifies the same record after a collapse.
const withSourceRowNumber = (row: LogisticsRow, index: number) => ({
    ...toGridRow(row),
    __sourceRowNumber: index + 1,
});

type LogisticsRow =
    | LogisticsCountryRow
    | LogisticsRegionRow
    | LogisticsRoutePointRow
    | LogisticsNomenclatureRow
    | LogisticsTransportRow
    | LogisticsOrgRow;

type LogisticsDictionaryTab = WorkspaceTab & {
    section: LogisticsSectionId;
    load: () => Promise<LogisticsDictionary<LogisticsRow>>;
};

type LogisticsUsersTab = WorkspaceTab & {
    section: "logisticsUsers";
};

type LogisticsRatesTab = WorkspaceTab & {
    section: "logisticsRates";
};

type LogisticsTab = LogisticsDictionaryTab | LogisticsUsersTab | LogisticsRatesTab;

const LOGISTICS_TABS: readonly LogisticsTab[] = [
    {
        id: "logisticsRates",
        section: "logisticsRates",
        label: "Ставки",
        reportMonth: null,
    },
    {
        id: "logisticsProductGroups",
        section: "logisticsProductGroups",
        label: "Номенклатура",
        reportMonth: null,
        separatorBefore: true,
        load: getLogisticsNomenclature,
    },
    {
        id: "logisticsCountries",
        section: "logisticsCountries",
        label: "Страны",
        reportMonth: null,
        load: getLogisticsCountries,
    },
    {
        id: "logisticsRegions",
        section: "logisticsRegions",
        label: "Субъекты РФ",
        reportMonth: null,
        load: getLogisticsRegions,
    },
    {
        id: "logisticsRoutePoints",
        section: "logisticsRoutePoints",
        label: "Пункты отправки/доставки",
        reportMonth: null,
        load: getLogisticsRoutePoints,
    },
    {
        id: "logisticsTransportTypes",
        section: "logisticsTransportTypes",
        label: "Типы транспорта и подвижного состава",
        reportMonth: null,
        load: getLogisticsTransportTypes,
    },
    {
        id: "logisticsOrgs",
        section: "logisticsOrgs",
        label: "Активы",
        reportMonth: null,
        load: getLogisticsOrgs,
    },
    {
        id: "logisticsUsers",
        section: "logisticsUsers",
        label: "Пользователи",
        reportMonth: null,
        separatorBefore: true,
    },
];

/** Stable identity: RevoGrid re-registers plugins when this array changes. */
const MERGE_PLUGINS = [CellMergePlugin];

/** Preserve up to four decimal places from the currency source. */
const USD_RATE_FORMAT = new Intl.NumberFormat("ru-RU", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 4,
});

const EMPTY_UNDO_ACTIONS = {
    canUndo: false,
    canRedo: false,
    onUndo: () => {},
    onRedo: () => {},
};

function defaultRatePeriod(): { month: string; year: string } {
    const now = new Date();
    const year = now.getFullYear();
    if (year >= 2025 && year <= 2028) {
        return { month: String(now.getMonth() + 1), year: String(year) };
    }
    return { month: "1", year: "2025" };
}

/** Stable empty default: inline `[]` would retrigger the period effect. */
const NO_RATE_PERIODS: import("@/shared/api/logistics").LogisticsRatePeriod[] = [];

const EMPTY_RESET_STATE = {
    resetColumnWidths: () => {},
    resetFiltersSorting: () => {},
};

export function LogisticsWorkspace({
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
    /** Tab restored from `?section=`. */
    initialSection?: string | null;
    /** Mirrors the active tab into the URL so a reload keeps it. */
    onSectionChange?: (section: string | null) => void;
    /** `SUPPORT_MAIL` — the mailbox of the header support control. */
    supportMail: string;
}) {
    const [user, setUser] = useState(currentUser);
    const [profileOpen, setProfileOpen] = useState(false);
    const [selectedTabId, setSelectedTabId] = useState<string | null>(initialSection);
    useApplySavedThemeOnMount(user.theme);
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
    const [initialRatePeriod] = useState(defaultRatePeriod);
    const [reportMode, setReportMode] = useState(false);
    const [reportStart, setReportStart] = useState(initialRatePeriod);
    const [reportEnd, setReportEnd] = useState(initialRatePeriod);
    const [rateMonth, setRateMonth] = useState<string>(() => {
        const stored = readToolbarFilters("logisticsRates")["month"];
        return typeof stored === "string" ? stored : initialRatePeriod.month;
    });
    const [rateYear, setRateYear] = useState<string>(() => {
        const stored = readToolbarFilters("logisticsRates")["year"];
        return typeof stored === "string" ? stored : initialRatePeriod.year;
    });
    const { data: ratePeriods } = useAsyncData(() => getLogisticsRatePeriods(), []);
    const [undoActions, setUndoActions] = useState(EMPTY_UNDO_ACTIONS);
    const [exportState, setExportState] = useState<LogisticsExportState>(EMPTY_EXPORT_STATE);
    const [exportDialogOpen, setExportDialogOpen] = useState(false);
    const [usdRate, setUsdRate] = useState<number | null>(null);
    const [sectionRoom, setSectionRoom] = useState<CollabRoom | null>(null);
    const { setFilter: setPanelFilter } = useToolbarFilters("logisticsRates");
    // Only months with a USD rate are selectable. The source is the corporate
    // `raw.planning_currency_rates` dump, so the toolbar never guesses a period.
    const availablePeriods = ratePeriods ?? NO_RATE_PERIODS;
    const rateYearOptions = useMemo(
        () =>
            [...new Set(availablePeriods.map((period) => period.year))]
                .sort((first, second) => second - first)
                .map((year) => ({ id: String(year), name: String(year) })),
        [availablePeriods],
    );
    const rateMonthOptions = useMemo(() => {
        const months = new Set(
            availablePeriods
                .filter((period) => period.year === Number(rateYear))
                .map((period) => period.month),
        );
        return MONTH_OPTIONS.filter((option) => months.has(Number(option.id)));
    }, [availablePeriods, rateYear]);
    useEffect(() => {
        if (availablePeriods.length === 0) return;
        const selected = availablePeriods.find(
            (period) => period.year === Number(rateYear) && period.month === Number(rateMonth),
        );
        if (selected !== undefined) return;
        // A stored URL filter may point at a month without a rate: move to the
        // newest available period and do not offer data entry for the old one.
        const newest = availablePeriods[0]!;
        setRateYear(String(newest.year));
        setRateMonth(String(newest.month));
        setPanelFilter("logisticsRates", "year", String(newest.year));
        setPanelFilter("logisticsRates", "month", String(newest.month));
    }, [availablePeriods, rateMonth, rateYear, setPanelFilter]);
    const [deleteState, setDeleteState] = useState<{
        canDelete: boolean;
        blockedReason: string | null;
        onDelete: () => void;
    }>({ canDelete: false, blockedReason: null, onDelete: () => {} });
    const { data: authConfig } = useAsyncData<AuthConfig | null>(getAuthConfig, []);
    const keycloakEnabled = authConfig?.keycloakEnabled === true;
    const {
        headerPinned,
        rowHeight,
        fillDirection,
        setHeaderPinned,
        setRowHeight,
        setFillDirection,
        resetRowHeight,
        showServiceColumns,
        setShowServiceColumns,
    } = useViewState(activeProjectKey);
    const projects = user.access ?? [];
    const activeProject = projects.find((project) => project.key === LOGISTICS_PROJECT_KEY);
    const isAdmin = isProjectAdmin(activeProject);
    // Only administrators can manage project users.
    const logisticsRole: LogisticsRole = isAdmin
        ? "admin"
        : activeProject?.roles.includes("reviewer")
          ? "reviewer"
          : activeProject?.roles.includes("asset_worker")
            ? "asset_worker"
            : "blocked";
    const visibleTabs = useMemo(
        () =>
            isAdmin
                ? LOGISTICS_TABS
                : LOGISTICS_TABS.filter((tab) => tab.section !== "logisticsUsers"),
        [isAdmin],
    );

    const handleProjectChange = useCallback(
        (key: string) => {
            onProjectChange(key);
        },
        [onProjectChange],
    );

    const handleStripReset = useCallback(
        (scope: "columnWidths" | "filtersSorting") => {
            if (scope === "columnWidths") gridResetState.resetColumnWidths();
            else void gridResetState.resetFiltersSorting();
        },
        [gridResetState],
    );

    const handleGridStats = useCallback((state: GridViewStats) => {
        setGridStats((current) => (sameGridViewStats(current, state) ? current : state));
    }, []);

    const handleClipboardState = useCallback(
        (next: ClipboardActions) => updateClipboardActions(setClipboardState, next),
        [],
    );

    useEffect(() => {
        // No selection yet, or a stale `?section=` that has no tab — fall back
        // to the first dictionary.
        const firstTab = visibleTabs[0];
        if (
            firstTab &&
            (selectedTabId === null || !visibleTabs.some((tab) => tab.id === selectedTabId))
        ) {
            setSelectedTabId(firstTab.id);
            onSectionChange?.(firstTab.id);
        }
    }, [selectedTabId, onSectionChange, visibleTabs]);

    // Browser back/forward changes `?section=` without remounting this
    // component, so follow the prop.
    useEffect(() => {
        if (initialSection && visibleTabs.some((tab) => tab.id === initialSection)) {
            setSelectedTabId(initialSection);
        }
    }, [initialSection, visibleTabs]);

    // A new tab is a new selection context — a label from the previous grid
    // must not linger in the footer.
    useEffect(() => {
        setSelectionLabel(null);
        setSelectionDetail(null);
    }, [selectedTabId]);

    const selectedTab =
        visibleTabs.find((tab) => tab.id === selectedTabId) ?? visibleTabs[0] ?? null;
    const treeSection =
        selectedTab?.section === "logisticsProductGroups" ? selectedTab.section : undefined;
    const [treeExpanded, setTreeExpanded] = useTreeExpansion(LOGISTICS_PROJECT_KEY, treeSection);
    const isUsersTab = selectedTab?.section === "logisticsUsers";
    const isRatesTab = selectedTab?.section === "logisticsRates";
    const isRatesReport = isRatesTab && reportMode;
    const changeReportPeriod = (endpoint: "start" | "end", month: string, year: string) => {
        const period = { month, year };
        const value = Number(year) * 12 + Number(month);
        if (endpoint === "start") {
            setReportStart(period);
            if (value > Number(reportEnd.year) * 12 + Number(reportEnd.month)) setReportEnd(period);
        } else {
            setReportEnd(period);
            if (value < Number(reportStart.year) * 12 + Number(reportStart.month))
                setReportStart(period);
        }
    };
    useUndoRedoShortcuts({
        enabled:
            (isRatesTab || isUsersTab) &&
            !isRatesReport &&
            logisticsRole !== "reviewer" &&
            logisticsRole !== "blocked",
        onUndo: undoActions.onUndo,
        onRedo: undoActions.onRedo,
    });
    useDeleteShortcut(
        (isRatesTab || isUsersTab) && !isRatesReport && deleteState.canDelete,
        deleteState.onDelete,
    );

    const header = (
        <AppHeader
            user={user}
            projects={projects}
            activeProjectKey={activeProjectKey}
            onProjectChange={handleProjectChange}
            onOpenProfile={() => setProfileOpen(true)}
            supportMail={supportMail}
        />
    );

    const actionItems: ActionItem[] = [
        ...buildClipboardActions({
            show: true,
            disabled: isFullscreenPending,
            canCopy: clipboardState.canCopy,
            canPaste: !isRatesReport && clipboardState.canPaste,
            onCopy: clipboardState.onCopy,
            onPaste: clipboardState.onPaste,
        }),
        ...buildHistoryActions({
            show: isRatesTab || isUsersTab,
            offline: false,
            canUndo: !isRatesReport && undoActions.canUndo,
            canRedo: !isRatesReport && undoActions.canRedo,
            onUndo: undoActions.onUndo,
            onRedo: undoActions.onRedo,
        }),
        ...(isUsersTab || isRatesTab
            ? buildDeleteAction({
                  show: true,
                  label: "Удалить запись",
                  disabled: isRatesReport || !deleteState.canDelete || isFullscreenPending,
                  blockedReason:
                      !isRatesReport && deleteState.canDelete
                          ? null
                          : (deleteState.blockedReason ?? NO_ROW_SELECTED_REASON),
                  onDelete: deleteState.onDelete,
                  shortcut: { key: "Del", aria: "Control+Delete" },
              })
            : []),
        buildExportAction({
            pending: exportState.pending,
            disabled: exportState.pending || isFullscreenPending,
            rowCount: exportState.rowCount,
            onPress: () => setExportDialogOpen(true),
            onCancel: exportState.cancel,
        }),
    ];

    const compactToolbar = useMediaQuery("(max-width: 40rem)");
    const reportPeriodSelects = (endpoint: "start" | "end") => {
        const period = endpoint === "start" ? reportStart : reportEnd;
        const months = availablePeriods.filter((item) => item.year === Number(period.year));
        return (
            <>
                <SmartSelect
                    options={MONTH_OPTIONS.filter((option) =>
                        months.some((item) => item.month === Number(option.id)),
                    )}
                    value={period.month}
                    placeholder="месяц"
                    ariaLabel={
                        endpoint === "start" ? "Месяц начала периода" : "Месяц окончания периода"
                    }
                    isDisabled={availablePeriods.length === 0}
                    fullWidth={false}
                    onOpenChange={setToolbarControlOpen}
                    onChange={(value) => {
                        if (typeof value === "string")
                            changeReportPeriod(endpoint, value, period.year);
                    }}
                />
                <SmartSelect
                    options={rateYearOptions}
                    value={period.year}
                    placeholder="год"
                    ariaLabel={
                        endpoint === "start" ? "Год начала периода" : "Год окончания периода"
                    }
                    isDisabled={availablePeriods.length === 0}
                    fullWidth={false}
                    onOpenChange={setToolbarControlOpen}
                    onChange={(value) => {
                        if (typeof value !== "string") return;
                        const candidates = availablePeriods.filter(
                            (item) => item.year === Number(value),
                        );
                        const month =
                            candidates.find((item) => item.month === Number(period.month))?.month ??
                            candidates[0]?.month;
                        if (month !== undefined) changeReportPeriod(endpoint, String(month), value);
                    }}
                />
            </>
        );
    };
    const periodFilters = (
        <>
            <Switch
                isSelected={reportMode}
                isDisabled={availablePeriods.length === 0}
                onChange={(enabled) => {
                    setReportMode(enabled);
                    if (enabled) {
                        const period = { month: rateMonth, year: rateYear };
                        setReportStart(period);
                        setReportEnd(period);
                    }
                    setSelectionLabel(null);
                    setSelectionDetail(null);
                    setGridStats(null);
                    setClipboardState({
                        canCopy: false,
                        canPaste: false,
                        onCopy: () => {},
                        onPaste: () => {},
                    });
                    setUndoActions(EMPTY_UNDO_ACTIONS);
                    setDeleteState({ canDelete: false, blockedReason: null, onDelete: () => {} });
                    setGridResetState(EMPTY_RESET_STATE);
                    setExportState(EMPTY_EXPORT_STATE);
                    setSectionRoom(null);
                    setUsdRate(null);
                }}
            >
                <Switch.Content>
                    <Switch.Control>
                        <Switch.Thumb />
                    </Switch.Control>
                    <span>
                        Режим<span className="logistics-report-label__space"> </span>
                        <br className="logistics-report-label__break" />
                        отчёта
                    </span>
                </Switch.Content>
            </Switch>
            <Separator isDecorative orientation="vertical" className="logistics-report-separator" />
            {reportMode ? (
                <div className="logistics-report-period">
                    <span className="toolbar-filters__caption">Период:</span>
                    <div className="logistics-report-period__start">
                        <span>с</span>
                        {reportPeriodSelects("start")}
                    </div>
                    <div className="logistics-report-period__end">
                        <span>по</span>
                        {reportPeriodSelects("end")}
                    </div>
                </div>
            ) : (
                <>
                    <span className="toolbar-filters__caption">Период:</span>
                    <SmartSelect
                        options={rateMonthOptions}
                        value={rateMonth}
                        placeholder="месяц"
                        compactLabel="мес."
                        compactBelow="sm"
                        ariaLabel="Месяц периода"
                        isDisabled={availablePeriods.length === 0}
                        fullWidth={false}
                        onOpenChange={setToolbarControlOpen}
                        onChange={(value) => {
                            if (typeof value !== "string") return;
                            setRateMonth(value);
                            setPanelFilter("logisticsRates", "month", value);
                        }}
                    />
                    <SmartSelect
                        options={rateYearOptions}
                        value={rateYear}
                        placeholder="год"
                        compactLabel="год"
                        compactBelow="sm"
                        ariaLabel="Год периода"
                        isDisabled={availablePeriods.length === 0}
                        fullWidth={false}
                        onOpenChange={setToolbarControlOpen}
                        onChange={(value) => {
                            if (typeof value !== "string") return;
                            setRateYear(value);
                            setPanelFilter("logisticsRates", "year", value);
                        }}
                    />
                    {usdRate !== null ? (
                        <>
                            <Separator
                                isDecorative
                                orientation="vertical"
                                className="logistics-report-separator"
                            />
                            <span className="toolbar-filters__caption">Курс валюты:</span>
                            <Input
                                aria-label="Курс валюты"
                                value={USD_RATE_FORMAT.format(usdRate)}
                                readOnly
                                variant="secondary"
                                className="toolbar-filters__rate-input"
                            />
                        </>
                    ) : null}
                </>
            )}
        </>
    );

    const toolbar = (
        // Stacked from the start: the period filters live in the tabs row on a
        // wide screen and move to their own row below it once the app header
        // hides «РепортКоллектор» and the view strip turns icon-only (≤ 40rem).
        <div className="table-toolbar table-toolbar--stacked">
            <div className="table-toolbar__row">
                <ToolbarFilters placement="inline" visible={isRatesTab && !compactToolbar}>
                    {periodFilters}
                </ToolbarFilters>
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
                    fillDirection={fillDirection}
                    onFillDirectionChange={setFillDirection}
                    rowHeight={rowHeight}
                    onRowHeightChange={setRowHeight}
                    onResetRowHeight={resetRowHeight}
                    treeExpanded={treeSection ? treeExpanded : undefined}
                    onTreeExpandedChange={treeSection ? setTreeExpanded : undefined}
                    onReset={handleStripReset}
                    columnResetLabel="Сбросить ширину столбцов"
                    isFullscreen={isFullscreen}
                    isFullscreenPending={isFullscreenPending}
                    onToggleFullscreen={() => void setFullscreenMode(!isFullscreen)}
                    onDropdownOpenChange={setToolbarControlOpen}
                />
            </div>
            <ToolbarFilters placement="below" visible={isRatesTab && compactToolbar}>
                {periodFilters}
            </ToolbarFilters>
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
                hasFormulas={selectedTab?.section === "logisticsRates" && !isRatesReport}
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

    if (logisticsRole === "blocked") {
        return (
            <main className="app-shell">
                {header}
                <div className="app-body">
                    <section className="workspace">
                        <div className="project-placeholder">
                            <p className="text-muted">
                                Доступ к проекту «Логистика» не предоставлен.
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
                    selectedTab.section === "logisticsRates" ? (
                        reportMode ? (
                            <LogisticsRatesReportSection
                                startMonth={Number(reportStart.month)}
                                startYear={Number(reportStart.year)}
                                endMonth={Number(reportEnd.month)}
                                endYear={Number(reportEnd.year)}
                                role={logisticsRole}
                                headerPinned={headerPinned}
                                rowHeight={rowHeight}
                                fillDirection={fillDirection}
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
                            <LogisticsRatesSection
                                month={Number(rateMonth)}
                                year={Number(rateYear)}
                                role={logisticsRole}
                                headerPinned={headerPinned}
                                rowHeight={rowHeight}
                                fillDirection={fillDirection}
                                showServiceColumns={showServiceColumns}
                                onServiceColumnsChange={setShowServiceColumns}
                                onGridStatsChange={handleGridStats}
                                onSelectionLabelChange={setSelectionLabel}
                                onSelectionDetailChange={setSelectionDetail}
                                onClipboardStateChange={handleClipboardState}
                                onResetState={setGridResetState}
                                onUndoStateChange={setUndoActions}
                                onUsdRateChange={setUsdRate}
                                onDeleteState={setDeleteState}
                                onExportState={setExportState}
                                onRoomChange={setSectionRoom}
                            />
                        )
                    ) : selectedTab.section === "logisticsUsers" ? (
                        <LogisticsUsersSection
                            key={selectedTab.id}
                            currentUserEmail={user.email}
                            keycloakEnabled={keycloakEnabled}
                            headerPinned={headerPinned}
                            rowHeight={rowHeight}
                            fillDirection={fillDirection}
                            onGridStatsChange={handleGridStats}
                            onSelectionLabelChange={setSelectionLabel}
                            onSelectionDetailChange={setSelectionDetail}
                            onClipboardStateChange={handleClipboardState}
                            onResetState={setGridResetState}
                            onDeleteState={setDeleteState}
                            onExportState={setExportState}
                            onUndoStateChange={setUndoActions}
                            onRoomChange={setSectionRoom}
                            showServiceColumns={showServiceColumns}
                            onServiceColumnsChange={setShowServiceColumns}
                        />
                    ) : (
                        <LogisticsDictionarySection
                            key={selectedTab.id}
                            treeExpanded={treeExpanded}
                            section={selectedTab.section}
                            load={selectedTab.load}
                            headerPinned={headerPinned}
                            rowHeight={rowHeight}
                            fillDirection={fillDirection}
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

/** One read-only dictionary tab: rows come straight from the external tables. */
function LogisticsDictionarySection({
    section,
    load,
    headerPinned,
    rowHeight,
    fillDirection,
    treeExpanded,
    onGridStatsChange,
    onSelectionLabelChange,
    onSelectionDetailChange,
    onClipboardStateChange,
    onResetState,
    onExportState,
}: {
    section: LogisticsSectionId;
    load: () => Promise<LogisticsDictionary<LogisticsRow>>;
    headerPinned: boolean;
    rowHeight: number;
    fillDirection?: FillDirection | undefined;
    treeExpanded: boolean;
    onGridStatsChange: (stats: GridViewStats) => void;
    onSelectionLabelChange: (label: string | null) => void;
    onSelectionDetailChange: (detail: string | null) => void;
    onClipboardStateChange: (state: ClipboardActions) => void;
    onResetState: (state: {
        resetColumnWidths: () => void;
        resetFiltersSorting: () => void;
    }) => void;
    onExportState: (state: LogisticsExportState) => void;
}) {
    // The countries and transport views merge the FIRST column over its run:
    // market → countries, transport type → vehicle types. The backend returns
    // the rows already grouped (key, then the sorted label). A user sorting or
    // any active column filter makes the merge impossible (the ranges are
    // computed over the data array, while the grid may hide/reorder rows), so
    // it is switched off in both cases.
    const buildCellMerge = useCallback(
        ({
            rows,
            filters,
            sortingActive,
        }: {
            rows: readonly LogisticsRow[];
            filters: Record<string, unknown>;
            sortingActive: boolean;
        }) => {
            if (sortingActive || Object.keys(filters).length > 0) return [];
            if (section === "logisticsCountries") {
                return countryMarketMerges(rows as LogisticsCountryRow[], false);
            }
            if (section === "logisticsRegions") {
                return districtMerges(rows as LogisticsRegionRow[], false);
            }
            if (section === "logisticsTransportTypes") {
                return transportTypeMerges(rows as LogisticsTransportRow[], false);
            }
            return [];
        },
        [section],
    );
    const requestExport = useCallback(
        (view: ReadonlyDictionaryExportView, fileName: string) =>
            exportLogisticsTable({
                section,
                headerPinned,
                columns: view.columns,
                rowIds: view.rowIds,
                fileName,
            }),
        [section, headerPinned],
    );

    return (
        <ReadonlyDictionarySection
            projectKey={LOGISTICS_PROJECT_KEY}
            section={section}
            load={load}
            headerPinned={headerPinned}
            rowHeight={rowHeight}
            fillDirection={fillDirection}
            toGridRow={withSourceRowNumber}
            plugins={section === "logisticsProductGroups" ? NOMENCLATURE_PLUGINS : undefined}
            treeConfig={section === "logisticsProductGroups" ? NOMENCLATURE_TREE_CONFIG : undefined}
            treeExpanded={section === "logisticsProductGroups" ? treeExpanded : undefined}
            defaultFilters={
                section === "logisticsProductGroups" ? NOMENCLATURE_GROUPS_ONLY : undefined
            }
            defaultSorting={section === "logisticsProductGroups" ? CHILD_COUNT_SORTING : undefined}
            mergePlugins={section === "logisticsProductGroups" ? undefined : MERGE_PLUGINS}
            buildCellMerge={buildCellMerge}
            onGridStatsChange={onGridStatsChange}
            onSelectionLabelChange={onSelectionLabelChange}
            onSelectionDetailChange={onSelectionDetailChange}
            onClipboardStateChange={onClipboardStateChange}
            onResetState={onResetState}
            onExportState={onExportState}
            requestExport={requestExport}
        />
    );
}
