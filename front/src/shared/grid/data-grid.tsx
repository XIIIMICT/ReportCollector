import { Tooltip } from "@heroui/react";
import {
    RevoGrid,
    type BeforeSaveDataDetails,
    type ColumnGrouping,
    type ColumnRegular,
    type Editors,
    type HyperFunc,
    type RangeArea,
    type RowHeaders,
    type VNode,
} from "@revolist/react-datagrid";
import type { GridPlugin } from "@revolist/revogrid";
import type { MergeData, TreeConfig } from "@revolist/rv-pro-trial";
import {
    useCallback,
    useEffect,
    useMemo,
    useRef,
    useState,
    forwardRef,
    useImperativeHandle,
    type CSSProperties,
    type MouseEvent as ReactMouseEvent,
    type MutableRefObject,
    type Ref,
} from "react";

import type { CellUpdate } from "@/shared/api/raw-materials";
import { findCreatedFocusCell } from "@/shared/grid/created-row-focus";
import {
    columnMenuItems,
    GridContextMenu,
    GridUnhideButton,
    type GridMenuItem,
    type GridMenuRequest,
} from "@/shared/grid/grid-header-menu";
import { selectionCellKeys, selectionRowCellKeys } from "@/shared/grid/grid-selection";
import {
    hiddenColumnBlocks,
    useGridHiddenColumns,
    type HiddenColumnAnchors,
} from "@/shared/grid/hidden-columns";
import { type HiddenColumnEntry } from "@/shared/grid/hidden-columns-list";
import { isColumnPinned, useGridPinnedColumns } from "@/shared/grid/pinned-columns";
import { reactEditor } from "@/shared/grid/react-editor";
import { createGridEpoch, createRevoGridAdapter } from "@/shared/grid/revo-grid-adapter";
import { useGridClipboard } from "@/shared/grid/use-grid-clipboard";
import { readStoredSorting, writeStoredSorting } from "@/shared/grid/use-grid-column-filters";
import { useGridEditGuards } from "@/shared/grid/use-grid-edit-guards";
import { useGridEnterNavigation } from "@/shared/grid/use-grid-enter-navigation";
import { useGridGlobalEvents } from "@/shared/grid/use-grid-global-events";
import { useGridKeyboard } from "@/shared/grid/use-grid-keyboard";
import { useGridScrollRestore } from "@/shared/grid/use-grid-scroll-restore";
import { useGridSelectionState } from "@/shared/grid/use-grid-selection-state";
import {
    useGridSorting,
    type GridSortingConfig,
    type GridSortingOrder,
} from "@/shared/grid/use-grid-sorting";
import {
    computeRowFacets,
    facetDisplay,
    facetWindow,
    precedingColumnFilters,
    rowMatchesFilters,
    searchRowFacets,
    withFilterMarkers,
    type ColumnFilter,
} from "@/shared/ui/column-filter-facets";
import { ColumnFilterPopover, type FacetSource } from "@/shared/ui/column-filter-popover";
import { RowGoToFilter } from "@/shared/ui/row-go-to-filter";
import type { FillDirection } from "@/shared/ui/use-view-state";

import { clearColumnWidths, loadColumnWidths, saveColumnWidths } from "./column-widths";
import { markEditorHandoff } from "./editor-handoff";
import {
    buildGridColumns,
    DESCRIPTORS,
    displayAwareCellCompare,
    exportColumnsFromGrid,
    facetOrderOf,
    facetTextOf,
    getEditableKeys,
    getVisibleDescriptors,
    markFilterableColumns,
    placeholderLastCellCompare,
    SERVICE_DESCRIPTORS,
    type ColumnDescriptor,
    type ExportColumn,
    type GridRow,
    type ReferenceOption,
    type SectionId,
} from "./grid-config";
import { SUMMARY_ROW_ID } from "./grid-constants";
import { extractEdits } from "./grid-edit";
import {
    DateEditor,
    MultiAssetEditor,
    ReferenceEditor,
    SelectEditor,
    UserEmailEditor,
} from "./grid-editors";
import {
    collectFunnelPositions,
    headerHeightForLines,
    sameFunnelPositions,
    sameUnhideButtons,
    shouldMeasureHeaderWrap,
} from "./grid-geometry";
import type { GridViewStats } from "./grid-types";
import { scrollScopeKey } from "./scroll-position";
import { describeSelection } from "./selection-label";

/**
 * The shared editable grid of the application.
 *
 * It is the table behind THREE projects — «Сырьё», «КППК» and the renovation
 * reference dictionaries — which is why it is named after what it IS and not
 * after one of its callers. It used to be `RawMaterialsGrid` in
 * `raw-materials-grid.tsx`, with a `.raw-materials-grid` root class styling all
 * of them: a name that told every reader of КППК and the renovation dictionaries
 * that they were looking at «Сырьё».
 *
 * The object-level plan is NOT a consumer: it renders its own RevoGrid
 * (`features/renovation/renovation-grid.tsx`), so a change made here does not
 * reach it.
 */
/** Which form a remembered position belongs to, and in which scope. */
export type ScrollPositionKey = {
    /** Stable form key: project + section + variant (e.g. `renovation:plan`). */
    form: string;
    /** Filters/sorting/version the position was taken in. */
    scope?: unknown;
};

/**
 * Stable empty pinned strip. The `pinnedTopSource` prop must ALWAYS be assigned
 * (even with no summary row): the React wrapper only writes props it receives,
 * so omitting the prop when a section has no summary left the previous
 * section's pinned row on the element — a blank strip appeared in every
 * dictionary after visiting «Предприятия». A fresh `[]` per render is not an
 * option either: Stencil's `@Watch` fires on every reference change.
 */
const EMPTY_PINNED_SOURCE: Record<string, unknown>[] = [];

/** Stable empty plugin/merge lists: a fresh array would reset the plugin setup on every render. */
const EMPTY_PLUGIN_LIST: GridPlugin[] = [];
/**
 * Shared empty lease map. `new Map()` as a default prop value is re-created on
 * every render for every caller that omits the prop, which breaks referential
 * equality and re-runs the column memo and the lease lookups with it.
 */
const EMPTY_LEASE_MAP: ReadonlyMap<string, { fullname: string; email: string }> = new Map();
/** The same for the remote-cell previews (tooltips over other users' cells). */
const EMPTY_CELL_INFO: ReadonlyMap<string, { name: string; label: string | null }> = new Map();

export type DataGridState = {
    columns: ExportColumn[];
    rowIds: string[];
    mergeRows: boolean;
};

export type DataGridHandle = {
    getExportState: () => Promise<DataGridState>;
    copySelection: () => Promise<void>;
    pasteIntoSelection: () => Promise<void>;
    /** Reset the cell range selection (same path as Escape). */
    clearSelection: () => void;
    /** Drop the persisted per-column widths — columns return to defaults. */
    resetColumnWidths: () => void;
    /** Clear every column filter and the user sorting. */
    resetFiltersSorting: () => Promise<void>;
    /**
     * After a create, keep the range on the next cell to the right IN THE NEW
     * ROW. The target is an id: the row may move anywhere under an active sort,
     * so the screen index of the placeholder is never reused.
     */
    focusCreatedRow: (rowId: string, columnKey: string) => void;
};

type Props = {
    section: SectionId;
    rows: GridRow[];
    isAdmin: boolean;
    keycloakEnabled?: boolean;
    showAssetColumn: boolean;
    readOnly: boolean;
    hasBaseline: boolean;
    /** Controlled «Закрепить заголовок» toggle (rendered in the view strip). */
    headerPinned: boolean;
    /** Whether the project-wide service columns are shown. */
    showServiceColumns: boolean;
    /** Show/hide the service columns for the whole project (the + button). */
    onServiceColumnsChange?: (visible: boolean) => void;
    /** Controlled RevoGrid data row height. */
    rowHeight: number;
    /** Enter advances filling right instead of down (project-wide view setting). */
    fillDirection?: FillDirection | undefined;
    /** Pinned summary row(s) rendered above the data (revo-grid `pinnedTopSource`). */
    pinnedTopSource?: Record<string, unknown>[] | undefined;
    assets: ReferenceOption[];
    deliveryBases: ReferenceOption[];
    /** Custom column set — overrides the built-in descriptors for the section. */
    columnDescriptors?: ColumnDescriptor[];
    /**
     * Whether the header sorts on click (default true). The КППК realization
     * view keeps sorting enabled and temporarily disables product-cell merges.
     */
    sortable?: boolean;
    /**
     * Sorting used only when the section has NO remembered user sorting. The
     * tree dictionaries open on their computed direct-child count, so the
     * first sort level is part of the form's contract, not a user's choice.
     * Stored sorting always wins; «Сбросить» restores this default.
     */
    defaultSorting?: ReadonlyArray<{ prop: string; order: GridSortingOrder }> | undefined;
    /**
     * Reports the ACTIVE sort levels (including the default one) so a caller can
     * derive row order from the same state the plugin sorts by — used by tree
     * dictionaries to number rows in the order the operator actually sees.
     */
    onSortingColumnsChange?:
        | ((columns: ReadonlyArray<{ prop: string; order: GridSortingOrder }>) => void)
        | undefined;
    /** Distinguishes width/sorting persistence when several grids share a section id. */
    namespace?: string;
    /**
     * Remember the row the user left and reopen the form there. The KEY names
     * the form (project + section), the value is the scope the position belongs
     * to — filters, sorting, version — so a position is only reused inside the
     * scope it was taken in. Omit it and the form keeps no position (it opens
     * at its own default, e.g. the renovation plan at the tail).
     */
    scrollPosition?: ScrollPositionKey | undefined;
    /**
     * RevoGrid pro plugins (trial build) — the «Реализация» form passes
     * CellMergePlugin for its merged product cells.
     */
    plugins?: GridPlugin[] | undefined;
    /**
     * TreeDataPlugin config (id/parent fields, expandAll). Set only on the
     * dictionary tab that renders a parent→children hierarchy.
     */
    treeConfig?: TreeConfig | undefined;
    treeExpanded?: boolean | undefined;
    /**
     * Merged-cell ranges (rowSpan) of the visible data — the «Реализация»
     * product column folds each product's region rows into one cell. Always
     * assigned (empty by default) so the prop never lingers after a section
     * switch — same trick as `pinnedTopSource`.
     */
    cellMerge?: MergeData[];
    onCommit: (updates: CellUpdate[]) => Promise<boolean>;
    onPlaceholderCommit: (patch: Record<string, unknown>) => Promise<boolean>;
    /** The server rejected the edits: the source must be restored (optimistic rollback). */
    onCommitFailed?: () => void;
    onSelectedRowsChange: (selection: { ids: string[]; wholeRows: boolean }) => void;
    onValidationError: (message: string) => void;
    onPasteSkipped?: (description: string) => void;
    /** The pasted range is bigger than the selection — values were trimmed by it. */
    onPasteTruncated?: () => void;
    /** Cells leased by others (active editing). */
    remoteLocks?: ReadonlyMap<string, { fullname: string; email: string }>;
    /** Cells selected by other members (presence) — also protected. */
    remotePresence?: ReadonlyMap<string, { fullname: string; email: string }>;
    onLockedCellEdit?: (key: string, ownerName: string) => void;
    onAcquireLease?: (keys: string[]) => void;
    onReleaseLease?: (keys: string[]) => void;
    onViewStatsChange?: (stats: GridViewStats) => void;
    /** Reports whether a user sorting is currently active. */
    onSortingChange?: (active: boolean) => void;
    onClipboardStateChange?: (state: { canPaste: boolean; canCopy: boolean }) => void;
    /** Completed selection (for presence): label and cell keys of the range. */
    onSelectionChange?: (selection: {
        label: string | null;
        cellKeys: string[];
        /** The selection spelled out for the status tooltip (header chain). */
        detail?: string | null;
    }) => void;
    /** Keys of cells where other members are (highlight + tooltip). */
    remoteCellInfo?: ReadonlyMap<string, { name: string; label: string | null }>;
    /**
     * The ??? corner's funnel was pressed (anchor = its rect). The owner opens
     * `RowGoToFilter` ? the shared component ? with its own totals.
     */
    onOpenGoTo?: (anchor: DOMRect) => void;
} & ClientColumnFilterOptions;

/**
 * What the grid needs to own its header filters client-side.
 *
 * Every column filter in the app is the same popover (see
 * `shared/ui/column-filter-popover.tsx`); what differs is where the options
 * come from. A client grid holds its rows in memory, so the WORKSPACE hands in
 * the visible rows and the grid computes the facets itself
 * (`computeRowFacets`) — no round trip, no server-side filter plumbing.
 *
 * `empty` when omitted: the grid then draws no funnels at all (an archived,
 * read-only view can pass nothing).
 */
type ClientColumnFilterOptions =
    | {
          /** Active filters keyed by column prop; the grid shows the active funnel. */
          filters: Record<string, ColumnFilter>;
          /** Commit the whole filter map (an empty map clears every column). */
          onFiltersChange: (filters: Record<string, ColumnFilter>) => void;
      }
    | {
          filters?: undefined;
          onFiltersChange?: undefined;
      }
    | undefined;

/** Debounce for sending a completed selection to presence (after release). */
const PRESENCE_DEBOUNCE_MS = 400;
/** The row-header («№») column width — also part of the table's full width. */
const ROW_HEADER_WIDTH = 52;

type GridSortingEvent = {
    sorting?: Record<string, GridSortingOrder | undefined>;
    sortingOrder?: Array<string | number>;
};

/** Marks a header-properties function that already adds the summary-merge class. */
function markSummaryMerge<T>(properties: T): T {
    Object.defineProperty(properties as object, "__summaryMerge", {
        value: true,
        enumerable: false,
    });
    return properties;
}

/** Does this header-properties function already add the summary-merge class? */
function hasSummaryMergeMarker(properties: ColumnRegular["columnProperties"] | undefined): boolean {
    const probe = properties as unknown as { __summaryMerge?: boolean } | undefined;
    return probe?.__summaryMerge === true;
}

export function sortingConfigFromEvent(detail: GridSortingEvent): GridSortingConfig {
    const sorting = detail.sorting ?? {};
    const order = detail.sortingOrder?.map(String) ?? Object.keys(sorting);
    return {
        columns: order.flatMap((prop) => {
            const direction = sorting[prop];
            return direction
                ? [{ prop, order: direction, cellCompare: placeholderLastCellCompare }]
                : [];
        }),
    };
}

/**
 * The shared editable grid of the application.
 *
 * It is the table behind THREE projects — «Сырьё», «КППК» and the renovation
 * reference dictionaries — which is why it is named after what it IS and not
 * after one of its callers. It used to be `RawMaterialsGrid` in
 * `raw-materials-grid.tsx`, with a `.raw-materials-grid` root class styling all
 * of them: a name that told every reader of КППК and the renovation dictionaries
 * that they were looking at «Сырьё».
 *
 * The object-level plan is NOT a consumer: it renders its own RevoGrid
 * (`features/renovation/renovation-grid.tsx`), so a change made here does not
 * reach it.
 */
function DataGridInner(
    {
        section,
        rows,
        isAdmin,
        keycloakEnabled = false,
        showAssetColumn,
        readOnly,
        hasBaseline,
        headerPinned,
        showServiceColumns,
        onServiceColumnsChange,
        rowHeight,
        fillDirection = "vertical",
        pinnedTopSource,
        assets,
        deliveryBases,
        columnDescriptors,
        sortable = true,
        defaultSorting,
        onSortingColumnsChange,
        namespace,
        plugins,
        treeConfig,
        treeExpanded,
        cellMerge,
        onCommit,
        onPlaceholderCommit,
        onCommitFailed,
        onSelectedRowsChange,
        onValidationError,
        onPasteSkipped,
        onPasteTruncated,
        remoteLocks = EMPTY_LEASE_MAP,
        remotePresence = EMPTY_LEASE_MAP,
        onLockedCellEdit,
        onAcquireLease,
        onReleaseLease,
        onViewStatsChange,
        onSortingChange,
        onClipboardStateChange,
        onSelectionChange,
        remoteCellInfo = EMPTY_CELL_INFO,
        filters: columnFilters,
        onFiltersChange,
        scrollPosition,
    }: Props,
    forwardedRef: Ref<DataGridHandle>,
) {
    const gridRef = useRef<HTMLRevoGridElement>(null);
    const treeInitialized = useRef(false);
    useEffect(() => {
        if (!treeConfig || treeExpanded === undefined) return;
        let cancelled = false;
        const grid = gridRef.current;
        if (!grid) return;
        const key = `reportcollector:tree-nodes:${section}`;
        const save = (event: Event) => {
            const ids = (event as CustomEvent<{ expandedRowIds: Set<unknown> }>).detail
                .expandedRowIds;
            try {
                localStorage.setItem(key, JSON.stringify([...ids]));
            } catch {
                /* Storage is optional. */
            }
        };
        void grid.getPlugins().then((plugins) => {
            if (cancelled) return;
            const tree = plugins.find(
                (plugin) => "expandAll" in plugin && "collapseAll" in plugin,
            ) as
                | {
                      expandAll: () => void;
                      collapseAll: () => void;
                      expandRowsById: (ids: Iterable<unknown>) => void;
                      getExpandedRowIds: () => Set<unknown>;
                  }
                | undefined;
            if (!tree) return;
            let saved: unknown = null;
            if (!treeInitialized.current) {
                try {
                    saved = JSON.parse(localStorage.getItem(key) ?? "null");
                } catch {
                    /* Use the default. */
                }
            }
            if (Array.isArray(saved)) {
                tree.collapseAll();
                tree.expandRowsById(saved);
            } else if (treeExpanded) tree.expandAll();
            else tree.collapseAll();
            treeInitialized.current = true;
            try {
                localStorage.setItem(key, JSON.stringify([...tree.getExpandedRowIds()]));
            } catch {
                /* Storage is optional. */
            }
            grid.addEventListener("tree-state-changed", save);
        });
        return () => {
            cancelled = true;
            grid.removeEventListener("tree-state-changed", save);
        };
    }, [section, treeConfig, treeExpanded]);
    const gridAdapter = useMemo(() => createRevoGridAdapter<GridRow>(gridRef), []);
    // CellMergePlugin binds its config to the grid's `cellMerge` DOM property
    // through the same property watcher as `hideColumns` (the plugin's setter
    // interceptor fires on any later assignment too), but the React wrapper's
    // typings don't know the prop — so it's assigned directly on the element.
    //
    // The merges are INDEX-based, so they only hold for the rows they were
    // computed on: once the view is FILTERED or SORTED, a merge can join two
    // unrelated records. Both triggers therefore turn them off, and this effect
    // must not put them back — it used to, because filtering does not change the
    // prop, but the state below survives only while nothing re-applies it.
    /** The merges the owner configured — restored when the view is reset. */
    const configuredCellMergeRef = useRef(cellMerge);
    configuredCellMergeRef.current = cellMerge;
    /**
     * Merges must be OFF while any header filter is active.
     *
     * `onBeforefilterapply` only covers the moment a filter is APPLIED — a filter
     * restored from `localStorage` on mount, or a source set while one is
     * active, never fires it, and the merges came back over the filtered rows
     * (a product block spanning two unrelated records). This is derived state
     * instead of an event, so every path into a filtered view agrees.
     */
    const filtersActive = columnFilters !== undefined && Object.keys(columnFilters).length > 0;
    const shellRef = useRef<HTMLDivElement>(null);
    const verticalScrollRef = useRef<HTMLDivElement>(null);
    const horizontalScrollRef = useRef<HTMLDivElement>(null);
    const [horizontalContentWidth, setHorizontalContentWidth] = useState(0);
    const filtersAppliedRef = useRef(false);
    // Unpinned mode: the external horizontal scrollbar is shown only when the
    // grid content actually overflows horizontally (native behavior elsewhere).
    const [hasHorizontalOverflow, setHasHorizontalOverflow] = useState(false);
    // The vertical scrollbar's lane: the width it takes away from the data area at
    // the grid's right edge. The custom horizontal strip must END before it, so the
    // two bars never overlap in the bottom-right corner (the renovation plan does
    // the same). revo-grid writes the reserved space into the strip's inline
    // min-width; overlay-scrollbar platforms report 0 (the bar paints over the grid
    // instead of taking a lane).
    const [verticalScrollbarLane, setVerticalScrollbarLane] = useState(0);
    const verticalScrollbarLaneRef = useRef(0);
    const measureVerticalScrollbarLane = useCallback(() => {
        const strip = gridRef.current?.querySelector(
            "revogr-scroll-virtual.vertical",
        ) as HTMLElement | null;
        const reserved = strip ? Number.parseFloat(strip.style.minWidth) : 0;
        const lane = Number.isFinite(reserved) && reserved > 0 ? Math.round(reserved) : 0;
        if (lane === verticalScrollbarLaneRef.current) return;
        verticalScrollbarLaneRef.current = lane;
        setVerticalScrollbarLane(lane);
    }, []);
    // `namespace` names the PROJECT (some call sites pass `project:section`), so
    // the part before the first colon is the storage scope in both shapes.
    const sortingScope = (namespace ?? section).split(":")[0] ?? section;
    const widthKeySection = namespace ?? section;
    const restoredWidthsRef = useRef<Map<string, number> | null>(null);
    if (restoredWidthsRef.current === null) {
        const saved = loadColumnWidths(sortingScope, widthKeySection);
        const restored = new Map<string, number>();
        for (const [prop, width] of saved) {
            restored.set(columnWidthKey(widthKeySection, prop), width);
        }
        restoredWidthsRef.current = restored;
    }
    const resizedWidthsRef = restoredWidthsRef as MutableRefObject<Map<string, number>>;
    // Bumped after a widths reset: the columns memo reads the ref, so it needs
    // a dependency change to rebuild with default sizes. Read as a `void`
    // statement inside the memo so the dependency is genuinely used — the linter
    // cannot see through `restoreColumnWidths` into the ref it touches.
    const [widthsVersion, setWidthsVersion] = useState(0);
    // The form whose position is remembered; both parts are per scope.
    const scrollFormKey = scrollPosition?.form ?? null;
    const scrollScope = scrollScopeKey(scrollPosition?.scope);
    const sortingBySectionRef = useRef(new Map<SectionId, GridSortingConfig>());
    /** The pointer state of the current header click (its Ctrl modifier). */
    const lastMouseEventRef = useRef<MouseEvent | null>(null);
    /**
     * Ctrl was held on the header click being handled. The plugin neither passes
     * the modifier through nor learns it, so it is captured from the click itself
     * (`onHeaderclick`) and read by `onBeforesorting` for that same click.
     */
    const additiveSortRef = useRef(false);
    /**
     * Sections whose remembered sorting has been restored. `localStorage` is
     * read ONCE per section, on mount: re-reading it on every render would let a
     * stale entry fight the user's own clicks.
     */
    const restoredSortingRef = useRef(new Set<SectionId>());
    /**
     * The live sorting of this section. `sortingBySectionRef` is the imperative
     * copy (event handlers read it without a re-render); this state is what lets
     * `columns` be rebuilt with the current `order` on every leaf.
     */
    const [sortingVersion, setSortingVersion] = useState(0);
    const bumpSorting = useCallback(() => setSortingVersion((version) => version + 1), []);
    /** Where the filter popovers remember their search drafts (same scheme). */
    const filterDraftScope = { project: sortingScope, section };
    const userSortedSectionsRef = useRef(new Set<SectionId>());
    /** Settles the burst of sort events into ONE header re-measure. */
    const sortMeasureTimer = useRef<number>(0);
    const [selectedRowIds, setSelectedRowIds] = useState<string[]>([]);
    const selectedRowIdSet = useMemo(() => new Set(selectedRowIds), [selectedRowIds]);
    const rowSelectionAnchorRef = useRef<number | null>(null);
    const rowValuesRef = useRef<Map<string, Readonly<Record<string, unknown>>>>(new Map());
    const scheduleScrollRemember = useGridScrollRestore({
        gridRef,
        gridAdapter,
        rows,
        rowHeight,
        scrollFormKey,
        scrollScope,
    });
    const activeLeaseRef = useRef<string | null>(null);
    const [selectionRange, setSelectionRange] = useState<RangeArea | null>(null);
    const [canPaste, setCanPaste] = useState(false);
    // Floating HeroUI Tooltip over cells occupied by another participant.
    const [remoteTooltip, setRemoteTooltip] = useState<{
        text: string;
        left: number;
        top: number;
    } | null>(null);
    const remoteTooltipTargetRef = useRef<Element | null>(null);

    useEffect(() => {
        rowValuesRef.current = new Map(rows.map((row) => [row.id, { ...row }]));
    }, [rows]);

    // The Ctrl modifier of a header click never reaches `beforesorting` (the
    // plugin reports neither it nor an `additive` flag), so the pointer event
    // that started the click is kept here: `onHeaderclick` reads it back.
    useEffect(() => {
        const grid = gridRef.current;
        if (!grid) return;
        const remember = (event: Event) => {
            lastMouseEventRef.current = event as MouseEvent;
        };
        grid.addEventListener("mousedown", remember, true);
        return () => {
            grid.removeEventListener("mousedown", remember, true);
        };
    }, []);

    // Reference columns sort by the label the user sees (e.g. «Аммиак (001)»),
    // not by the UUID stored in the cell.
    const sortCellCompare = useMemo(
        () =>
            displayAwareCellCompare(
                new Map(
                    (columnDescriptors ?? DESCRIPTORS[section] ?? []).flatMap((descriptor) =>
                        descriptor.displayKey
                            ? [[descriptor.key, descriptor.displayKey] as const]
                            : [],
                    ),
                ),
            ),
        [columnDescriptors, section],
    );

    // The form's own first sort level. Storage keeps only `prop` + `order`, so
    // this is rebuilt with the live comparator exactly like a remembered one.
    const defaultSortColumns = useMemo<GridSortingConfig["columns"]>(
        () =>
            (defaultSorting ?? []).map(({ prop, order }) => ({
                prop,
                order,
                cellCompare: sortCellCompare,
            })),
        [defaultSorting, sortCellCompare],
    );

    // A remembered sorting is rebuilt into a full config (with the comparator the
    // grid needs) once per section. Storage keeps only `prop` + `order`, so a
    // column that no longer exists simply drops out.
    //
    // The users dictionaries are a special case only in what happens with NO
    // stored sorting: nothing. They arrive ordered by «ФИО» FROM THE SERVER, which
    // is a default the backend owns — the grid must not invent a `fullname:asc`
    // of its own, or a click on another column would come back rewritten to it.
    if (!restoredSortingRef.current.has(section) && typeof window !== "undefined") {
        restoredSortingRef.current.add(section);
        const stored = readStoredSorting(sortingScope, section);
        // A stored user order wins over the form default; an empty one (a reset,
        // or a section never touched) lets the default take the first level.
        // Both are USER sorting as far as the header arrows go: without the
        // class the indicator stays hidden although the rows are ordered.
        const columns =
            stored.length > 0
                ? stored.map((entry) => ({
                      prop: entry.prop,
                      order: entry.order,
                      cellCompare: sortCellCompare,
                  }))
                : defaultSortColumns;
        if (columns.length > 0) {
            userSortedSectionsRef.current.add(section);
            sortingBySectionRef.current.set(section, { columns });
        }
    }

    // Always OUR sorting — the user's clicks, a restored one, or nothing. It is
    // pushed to the plugin IMPERATIVELY (see `pushSortingToPlugin`), not through a
    // `sorting` prop: the plugin reads the column list order as the sort PRIORITY,
    // and a prop property arrives asynchronously, in an order React does not
    // promise — which came back as swapped sort levels after a reload.
    // Always OUR sorting — the user's clicks, a restored one, or nothing. It is
    // pushed to the plugin IMPERATIVELY (see `syncSortingToPlugin`), not through a
    // `sorting` prop: the plugin reads the column list order as the sort PRIORITY,
    // and a prop property arrives asynchronously and in an order React does not
    // promise — which came back as swapped sort levels after a reload.

    const descriptors = useMemo(
        () =>
            getVisibleDescriptors(section, showAssetColumn, showServiceColumns, {
                keycloakEnabled,
                descriptors: columnDescriptors,
            }),
        [section, showAssetColumn, showServiceColumns, keycloakEnabled, columnDescriptors],
    );
    const descriptorByKey = useMemo(
        () => new Map(descriptors.map((descriptor) => [descriptor.key, descriptor])),
        [descriptors],
    );
    const { pushSortingToPlugin, sortingActive } = useGridSorting({
        gridRef,
        sortingBySectionRef,
        section,
        sortingVersion,
        onSortingChange,
        sortCellCompare,
    });

    // One place reports the effective sorting to callers that need the row order
    // (tree numbering). `sortingVersion` changes on every restore/click/reset;
    // the ref is the single source of truth, so no other call site is missed.
    useEffect(() => {
        const columns = sortingBySectionRef.current.get(section)?.columns ?? [];
        onSortingColumnsChange?.(columns.map(({ prop, order }) => ({ prop, order })));
    }, [onSortingColumnsChange, section, sortingVersion]);

    // ── Hidden data columns ────────────────────────────────────────────────
    // Persisted per table (project scope + section) exactly like the filters
    // and sorting. Fixed columns and the project-wide service columns are not
    // part of this set: they have their own rules.
    const { hidden, hide, show } = useGridHiddenColumns(sortingScope, section);
    const { overrides: pinnedOverrides, setMany: setPinnedMany } = useGridPinnedColumns(
        sortingScope,
        section,
    );
    const dataDescriptors = useMemo(
        () =>
            getVisibleDescriptors(section, showAssetColumn, false, {
                keycloakEnabled,
                descriptors: columnDescriptors,
            }),
        [section, showAssetColumn, keycloakEnabled, columnDescriptors],
    );
    /** Columns pinning to the left for the CURRENT table. */
    const pinnedKeys = useMemo(
        () =>
            new Set(
                dataDescriptors
                    .filter((descriptor) =>
                        isColumnPinned(descriptor.key, pinnedOverrides, descriptor.pinned),
                    )
                    .map((descriptor) => descriptor.key),
            ),
        [dataDescriptors, pinnedOverrides],
    );
    const hideableKeys = useMemo(
        () =>
            new Set(
                dataDescriptors
                    .filter((descriptor) => !pinnedKeys.has(descriptor.key))
                    .map((descriptor) => descriptor.key),
            ),
        [dataDescriptors, pinnedKeys],
    );
    const effectiveHidden = useMemo<HiddenColumnAnchors>(() => {
        const result: HiddenColumnAnchors = {};
        for (const [prop, anchor] of Object.entries(hidden)) {
            if (hideableKeys.has(prop)) result[prop] = anchor;
        }
        return result;
    }, [hidden, hideableKeys]);
    const hiddenKeys = useMemo(() => new Set(Object.keys(effectiveHidden)), [effectiveHidden]);
    const hiddenBlocks = useMemo(
        () =>
            hiddenColumnBlocks(
                dataDescriptors.map((descriptor) => descriptor.key),
                effectiveHidden,
            ),
        [dataDescriptors, effectiveHidden],
    );
    /**
     * The numbered hidden-column list of this table: data columns in their
     * full order, then the service trio while its project flag is off. The
     * number is the column's place in the TABLE, never the list index.
     */
    const hiddenColumnEntries = useMemo<HiddenColumnEntry[]>(() => {
        const entries: HiddenColumnEntry[] = [];
        dataDescriptors.forEach((descriptor, index) => {
            if (effectiveHidden[descriptor.key] === undefined) return;
            entries.push({
                number: index + 1,
                path: [...(descriptor.path ?? []), descriptor.label],
            });
        });
        if (!showServiceColumns) {
            SERVICE_DESCRIPTORS.forEach((descriptor, index) => {
                entries.push({
                    number: dataDescriptors.length + index + 1,
                    path: [descriptor.label],
                });
            });
        }
        return entries;
    }, [dataDescriptors, effectiveHidden, showServiceColumns]);
    const serviceKeys = useMemo(
        () => new Set(SERVICE_DESCRIPTORS.map((descriptor) => descriptor.key)),
        [],
    );
    /** The shared column/row context menu (opened by a header or a row number). */
    const [gridMenu, setGridMenu] = useState<GridMenuRequest | null>(null);
    const [gridMenuOpen, setGridMenuOpen] = useState(false);
    /**
     * Rows the user pinned. Session-only (unlike the persisted column pins):
     * a pinned row stays in the main source and gets a READ-ONLY copy right
     * under the column-number strip, so nothing is re-indexed and the original
     * remains where the user found it.
     */
    const [pinnedRowIds, setPinnedRowIds] = useState<string[]>([]);
    const pinnedRowIdSet = useMemo(() => new Set(pinnedRowIds), [pinnedRowIds]);
    /**
     * Snapshots of the pinned rows. The copy must survive a filter that hides
     * the original (filtering/sorting are VIEW state and must not evict a pin),
     * so the row is kept here and refreshed from `rows` while it still exists.
     */
    const [pinnedRowSnapshots, setPinnedRowSnapshots] = useState<Record<string, GridRow>>({});
    /**
     * The numbers the pinned copies show. Captured from the RENDERED row order
     * (RevoGrid sorts its own source, so `visibleRows` is not the display
     * order) and refreshed after every source pass — a pinned copy must keep
     * the same number as the row it mirrors.
     */
    const [pinnedRowNumbers, setPinnedRowNumbers] = useState<Record<string, number>>({});
    const pinnedRowIdsRef = useRef(pinnedRowIds);
    pinnedRowIdsRef.current = pinnedRowIds;
    // Row pins are session-only AND table-scoped: an id from another section
    // must not come back when the user returns to it. Sorting and filtering do
    // NOT reset them.
    useEffect(() => {
        setPinnedRowIds([]);
        setPinnedRowSnapshots({});
        setPinnedRowNumbers({});
    }, [section, sortingScope]);
    const [unhideButtons, setUnhideButtons] = useState<
        Array<{
            key: string;
            props: string[];
            entries: HiddenColumnEntry[];
            left: number;
            top: number;
            label: string;
            service: boolean;
            priority: number;
        }>
    >([]);
    const unhideLayerRef = useRef<HTMLDivElement>(null);

    const mergesSuppressed = filtersActive || sortingActive || hiddenKeys.size > 0;
    // The event handlers below are registered once and must not restore
    // index-based merges after the column set changed.
    const hiddenActiveRef = useRef(false);
    hiddenActiveRef.current = hiddenKeys.size > 0;
    useEffect(() => {
        const grid = gridRef.current;
        if (grid && cellMerge !== undefined) grid.cellMerge = mergesSuppressed ? [] : cellMerge;
    }, [cellMerge, mergesSuppressed, section, sortingVersion]);

    /**
     * The applied filters spelled out as header chains, leaf LAST: a grouped
     * column reads «Иерархия → Лист», exactly the order its headers stack on
     * screen. `path` holds the group labels of a descriptor; a column without a
     * group is just its own label.
     */
    /**
     * The active sorting spelled out as header chains, in RevoGrid's own order
     * (its `sortingOrder` decides which column wins). A sorted column whose
     * descriptor is missing — a synthetic one — is skipped: its label would be
     * meaningless in a tooltip.
     */
    const sortedColumnPaths = useCallback(() => {
        const sorting = sortingBySectionRef.current.get(section);
        if (!sorting) return [];
        return sorting.columns
            .map((column) => {
                const descriptor = descriptorByKey.get(column.prop);
                return descriptor
                    ? { path: [...(descriptor.path ?? []), descriptor.label], order: column.order }
                    : null;
            })
            .filter((entry): entry is { path: string[]; order: "asc" | "desc" } => entry !== null);
    }, [descriptorByKey, section]);

    const filteredColumnPaths = useCallback(() => {
        return Object.keys(columnFilters ?? {}).flatMap((column) => {
            const descriptor = descriptorByKey.get(column);
            return descriptor ? [[...(descriptor.path ?? []), descriptor.label]] : [];
        });
    }, [columnFilters, descriptorByKey]);

    // ── Header column filters (client-side) ────────────────────────────────
    // Every table uses the SAME popover (`ColumnFilterPopover`); here the
    // facets are computed from the rows already in memory instead of being
    // fetched. The grid only owns the plumbing: which column is open, where
    // its funnel is, and the filtered source the grid renders.
    // The filters are the workspace's state, so they are also what enables the
    // funnels: a form that passes the map gets them, a read-only/archive view
    // that passes nothing renders a plain header.
    const filteringEnabled = columnFilters !== undefined && onFiltersChange !== undefined;
    /**
     * The header funnels, drawn as an OVERLAY over RevoGrid's header.
     *
     * They cannot live in the header template: RevoGrid mounts that template
     * inside `.header-content`, and its sorted state rewrites that box
     * (`position: absolute` + `margin-left: 24px` for the sort arrow), dragging
     * anything inside it sideways. Positioned from the header CELLS' rects — the
     * one geometry RevoGrid keeps between states — a funnel is immune to sorting,
     * resizing and re-rendering alike.
     */
    const funnelLayerRef = useRef<HTMLDivElement>(null);
    const [funnels, setFunnels] = useState<
        Array<{ prop: string; label: string; left: number; top: number; height: number }>
    >([]);
    // The «№» corner's go-to popover (shared component, own numbering). The
    // row-header template reaches the opener through a ref: the row headers are
    // built once, and a setter in their dependency list would rebuild them on
    // every render.
    const [goToTarget, setGoToTarget] = useState<DOMRect | null>(null);
    const openGoToRef = useRef<((anchor: DOMRect) => void) | null>(null);
    openGoToRef.current = setGoToTarget;
    const visibleRowCountRef = useRef(0);
    const [filterTarget, setFilterTarget] = useState<{
        column: string;
        label: string;
        anchor: DOMRect;
        /** Display text of the selected cell, if any — seeds the popover. */
        seed?: string | null;
    } | null>(null);

    const activeFilters = useMemo(
        () => (filteringEnabled ? Object.values(columnFilters) : []),
        [columnFilters, filteringEnabled],
    );
    // A ref mirror for the filter plugins/columns built ONCE: they must read the
    // live filters without being rebuilt on every keystroke of the popover.
    const activeFiltersRef = useRef<ColumnFilter[]>(activeFilters);
    activeFiltersRef.current = activeFilters;
    const facetTextRef = useRef<(column: string, row: Record<string, unknown>) => unknown>(
        () => undefined,
    );

    /** The text a column is filtered by — exactly what its cell renders. */
    const facetText = useCallback(
        (column: string, row: Record<string, unknown>) =>
            facetTextOf(descriptorByKey.get(column), row),
        [descriptorByKey],
    );
    /** Text sorts alphabetically; numbers and dates sort numerically. */
    const facetOrder = useCallback(
        (column: string) => facetOrderOf(descriptorByKey.get(column)),
        [descriptorByKey],
    );
    /**
     * The NUMERIC value behind a numeric column's display text. A range search
     * compares numbers, and the display string is formatted («3 361») — parsing
     * it back is a guess; the row already holds the value.
     */
    const facetNumber = useCallback(
        (column: string, row: Record<string, unknown>) => {
            const descriptor = descriptorByKey.get(column);
            if (!descriptor) return undefined;
            if (descriptor.kind !== "number" && descriptor.kind !== "calculated") return undefined;
            const raw = row[descriptor.displayKey ?? descriptor.key];
            if (raw === null || raw === undefined || raw === "") return undefined;
            const parsed = typeof raw === "number" ? raw : Number(raw);
            return Number.isFinite(parsed) ? parsed : undefined;
        },
        [descriptorByKey],
    );
    facetTextRef.current = facetText;

    // Options use only preceding filters, preserving every choice when editing
    // an earlier step. Final rows still apply all constraints with AND.
    /** Real records only: the «＋» row and deleted ghosts are not data. */
    const realRows = useMemo(
        () => rows.filter((row) => !row.isPlaceholder && !row.isDeleted),
        [rows],
    );

    const facetSourceFor = useCallback(
        (column: string): FacetSource => {
            const others = precedingColumnFilters(activeFilters, column);
            // Virtual rows are not records: the «＋» placeholder has no values at
            // all, so counting it put a phantom entry in the «Пустые» bucket and
            // inflated every count by one.
            const source =
                others.length === 0
                    ? realRows
                    : realRows.filter((row) => rowMatchesFilters(row, others, facetText));
            const facets = computeRowFacets(
                source,
                (row) => facetText(column, row),
                facetOrder(column),
                (row) => facetNumber(column, row),
            );
            // The search narrows the WHOLE computed set before the window is cut
            // — the same rule `rowFacetSource` applies, kept here because this
            // source is already narrowed by the other columns' filters.
            return async (_column, { offset, limit, search }) =>
                facetWindow(searchRowFacets(facets, search), offset, limit, facets.values.length);
        },
        [activeFilters, facetNumber, facetOrder, facetText, realRows],
    );

    /**
     * The rows RevoGrid renders: the workspace source narrowed by the active
     * filters. `isPlaceholder` (the «＋» row) always survives — it is the way to
     * add a record and must not vanish because of a filter.
     */
    const visibleRows = useMemo(() => {
        if (!filteringEnabled || activeFilters.length === 0) return rows;
        return rows.filter(
            (row) => row.isPlaceholder || rowMatchesFilters(row, activeFilters, facetText),
        );
    }, [activeFilters, facetText, filteringEnabled, rows]);

    /**
     * Keep a pinned snapshot in step with its source row and drop it when the
     * row is really gone from `rows`. `visibleRows` is the FILTERED view: using
     * it here would evict a pin as soon as a filter hides the row.
     */
    useEffect(() => {
        setPinnedRowSnapshots((previous) => {
            const ids = Object.keys(previous);
            if (ids.length === 0) return previous;
            const byId = new Map(rows.map((row) => [row.id, row]));
            let changed = false;
            const next: Record<string, GridRow> = {};
            for (const id of ids) {
                const live = byId.get(id);
                if (!live) {
                    changed = true;
                    continue;
                }
                next[id] = live;
                if (live !== previous[id]) changed = true;
            }
            return changed ? next : previous;
        });
    }, [rows]);

    /**
     * The read-only snapshots shown in the pinned strip. Filtering and sorting
     * are view state: a pinned copy survives both, even when its original row
     * is filtered out. The copy carries the row's current number and a unique
     * id so RevoGrid treats it as a separate record.
     */
    const pinnedCopyRows = useMemo<GridRow[]>(() => {
        if (pinnedRowIds.length === 0) return [];
        const copies: GridRow[] = [];
        for (const id of pinnedRowIds) {
            const row = pinnedRowSnapshots[id];
            if (!row || row.isPlaceholder) continue;
            const fallbackNumber = rows.findIndex((candidate) => candidate.id === id) + 1;
            copies.push({
                ...row,
                id: `${row.id}::pinned`,
                __pinnedCopy: true,
                __pinSourceId: row.id,
                __pinNumber: pinnedRowNumbers[id] ?? (fallbackNumber > 0 ? fallbackNumber : null),
            });
        }
        return copies;
    }, [pinnedRowIds, pinnedRowNumbers, pinnedRowSnapshots, rows]);

    /** The summary row (if any) stays FIRST; the pinned copies follow it. */
    const gridPinnedTopSource = useMemo<Record<string, unknown>[]>(() => {
        const summary = pinnedTopSource ?? EMPTY_PINNED_SOURCE;
        if (pinnedCopyRows.length === 0) return summary;
        return [...summary, ...pinnedCopyRows];
    }, [pinnedCopyRows, pinnedTopSource]);

    /** Scroll to a 1-based position in the rows the grid currently shows. */
    const scrollToRowPosition = useCallback(async (position: number) => {
        const grid = gridRef.current;
        if (!grid) return;
        await grid.scrollToRow(position - 1);
    }, []);

    useEffect(() => {
        visibleRowCountRef.current = 0;
    }, [visibleRows]);

    const applyColumnFilter = useCallback(
        (column: string, filter: ColumnFilter | null) => {
            if (!filteringEnabled) return;
            const next = { ...columnFilters };
            if (filter === null) delete next[column];
            else next[column] = filter;
            onFiltersChange(next);
        },
        [columnFilters, filteringEnabled, onFiltersChange],
    );

    // The active state of a column funnel is a RevoGrid column flag, and
    // `updateColumns` is the public way to change a column after render.
    useEffect(() => {
        const grid = gridRef.current;
        if (!grid) return;
        void (async () => {
            const current = (await gridAdapter.getColumns()) as (ColumnRegular | ColumnGrouping)[];
            const leaves = current.flatMap((column) =>
                (column as ColumnGrouping).children?.length
                    ? ((column as ColumnGrouping).children as ColumnRegular[])
                    : [column as ColumnRegular],
            );
            const changed = withFilterMarkers(leaves, columnFilters ?? {});
            if (changed.length > 0) await grid.updateColumns(changed);
        })();
    }, [columnFilters]);

    const editableKeys = useMemo(
        () =>
            getEditableKeys(section, isAdmin, showAssetColumn, keycloakEnabled, columnDescriptors),
        [isAdmin, section, showAssetColumn, keycloakEnabled, columnDescriptors],
    );

    const editors = useMemo<Editors>(
        () => ({
            multiAssets: reactEditor(MultiAssetEditor),
            reference: reactEditor(ReferenceEditor),
            select: reactEditor(SelectEditor),
            date: reactEditor(DateEditor),
            user: reactEditor(UserEmailEditor),
        }),
        [],
    );

    const commitCallbacksRef = useRef({ onCommit, onPlaceholderCommit });
    commitCallbacksRef.current = { onCommit, onPlaceholderCommit };
    const columns = useMemo(() => {
        // Referenced on purpose: `restoreColumnWidths` below reads the widths
        // through a ref (not reactive), so this counter is the only signal that
        // a reset happened and the columns must be rebuilt.
        void widthsVersion;
        // Same reason: the leaves carry the sorting `order`, so a new sorting
        // must rebuild them — see the `activeOrders` block below.
        void sortingVersion;
        const next = buildGridColumns(section, {
            isAdmin,
            showAssetColumn,
            keycloakEnabled,
            readOnly,
            hasBaseline,
            assets,
            deliveryBases,
            selectedRowIds: selectedRowIdSet,
            showServiceColumns,
            remoteLocks,
            remoteCellInfo,
            hiddenKeys,
            pinnedKeys,
            ...(columnDescriptors && { descriptors: columnDescriptors }),
            onBooleanChange: (row, field, value) => {
                if (row.isPlaceholder)
                    void commitCallbacksRef.current.onPlaceholderCommit({ [field]: value });
                else void commitCallbacksRef.current.onCommit([{ rowId: row.id, field, value }]);
            },
            onPlaceholderCommit: (patch) => commitCallbacksRef.current.onPlaceholderCommit(patch),
        });
        // The SUMMARY row, never a pinned copy: a grid without a summary must
        // not merge its header over the first pinned copy.
        const summaryRow = pinnedTopSource?.[0];
        // Sorting is carried BOTH ways: by the `sorting` prop (the sorting job
        // itself) and by the columns' own `order` (`columnChanged` collects it
        // into `aftercolumnsset`). RevoGrid's sorting plugin tracks its current
        // order ONLY through `aftercolumnsset`, so a config applied without the
        // column orders is invisible to it: `getNextOrder(undefined)` then starts
        // every click from `asc` again, and the header reads a stale direction.
        // One source of truth — `sortingBySectionRef` — feeds both.
        const activeOrders = new Map<string, GridSortingOrder>();
        for (const entry of sortingBySectionRef.current.get(section)?.columns ?? []) {
            activeOrders.set(entry.prop, entry.order);
        }
        // A column set is REBUILT, never patched: RevoGrid diffs columns by
        // identity, so a leaf mutated in place never reaches `columnChanged` and
        // the plugin would keep seeing no sorting at all.
        const withSorting = next.map((column) => {
            const grouping = column as ColumnGrouping;
            if (grouping.children?.length) {
                return {
                    ...grouping,
                    children: (grouping.children as ColumnRegular[]).map((leaf) => {
                        const patched = { ...leaf } as ColumnRegular & {
                            order?: GridSortingOrder;
                        };
                        const order =
                            leaf.prop === null ? undefined : activeOrders.get(String(leaf.prop));
                        if (order === undefined) delete patched.order;
                        else patched.order = order;
                        if (!sortable) patched.sortable = false;
                        return patched;
                    }),
                } as ColumnGrouping;
            }
            const leaf = column as ColumnRegular;
            const patched = { ...leaf } as ColumnRegular & { order?: GridSortingOrder };
            const order = leaf.prop === null ? undefined : activeOrders.get(String(leaf.prop));
            if (order === undefined) delete patched.order;
            else patched.order = order;
            if (!sortable) patched.sortable = false;
            return patched;
        });
        // Tag the pinned summary row's cells so CSS can draw them like the
        // plan's summary (one vertical + one bottom border, white empty cells,
        // a green numeric cell) and the row header can hide its number.
        for (const column of withSorting) {
            const leaves = (column as ColumnGrouping).children?.length
                ? ((column as ColumnGrouping).children as ColumnRegular[])
                : [column as ColumnRegular];
            for (const leaf of leaves) {
                // A column whose summary cell stays empty merges with it: the
                // header cell stretches over the summary row, so the column
                // reads as one tall header cell (the totals columns — the only
                // ones carrying a value — keep a separate header cell).
                const summaryValue = summaryRow?.[String(leaf.prop)];
                const mergeHeader =
                    summaryRow !== undefined &&
                    (summaryValue === undefined || summaryValue === null || summaryValue === "");
                if (mergeHeader) {
                    const baseHeader = leaf.columnProperties;
                    // A NEW function per leaf, never one already carrying the
                    // marker: the header re-renders repeatedly (a sorting bump
                    // rebuilds the columns), and reading its own marker from the
                    // base would accumulate one more wrap per render.
                    if (!hasSummaryMergeMarker(baseHeader)) {
                        const mergedHeaderProperties = ((props: unknown) => {
                            const result = (baseHeader ? baseHeader(props as never) : undefined) as
                                | { className?: Record<string, boolean> }
                                | undefined;
                            return {
                                ...result,
                                className: {
                                    ...result?.className,
                                    "report-header-cell--summary-merge": true,
                                },
                            };
                        }) as NonNullable<ColumnRegular["columnProperties"]>;
                        leaf.columnProperties = markSummaryMerge(mergedHeaderProperties);
                    }
                }
                const base = leaf.cellProperties;
                const newCellProperties = ((props: { model: unknown; prop: string }) => {
                    const result = (base ? base(props as never) : undefined) as
                        | { className?: Record<string, boolean> }
                        | undefined;
                    if ((props.model as { id?: string } | undefined)?.id !== SUMMARY_ROW_ID) {
                        return result;
                    }
                    const value = (props.model as Record<string, unknown>)[props.prop];
                    return {
                        ...result,
                        className: {
                            ...result?.className,
                            "data-grid__summary-cell": true,
                            "data-grid__summary-cell--filled": typeof value === "number",
                        },
                    };
                }) as ColumnRegular["cellProperties"];
                if (newCellProperties !== undefined) {
                    leaf.cellProperties = newCellProperties;
                }
            }
        }
        // Every leaf gets RevoGrid's own `.rv-filter` funnel so the header
        // affordance is the one users already know; the filter itself is OURS
        // (the popover reads the grid, not RevoGrid's panel).
        // RevoGrid draws its own header (the plan replaces it with an overlay),
        // so the funnels come through its API: `columnTemplate` makes the grid
        // render a `.rv-filter` button. Ours is what the click opens — the click
        // is intercepted in the capture phase below.
        markFilterableColumns(withSorting, descriptors);
        restoreColumnWidths(withSorting, resizedWidthsRef.current, widthKeySection);
        return withSorting;
    }, [
        assets,
        columnDescriptors,
        deliveryBases,
        hasBaseline,
        hiddenKeys,
        pinnedKeys,
        isAdmin,
        keycloakEnabled,
        showAssetColumn,
        pinnedTopSource,
        readOnly,
        remoteCellInfo,
        remoteLocks,
        selectedRowIdSet,
        section,
        showServiceColumns,
        sortable,
        sortingVersion,
        widthKeySection,
        widthsVersion,
    ]);

    // A ref mirror for the header-funnel click handler, which is registered once
    // and must still read the columns of the CURRENT form tab.
    const flatColumnsRef = useRef<ColumnRegular[]>([]);

    const flatColumns: ColumnRegular[] = useMemo(
        () =>
            columns.flatMap((column) =>
                (column as ColumnGrouping).children?.length
                    ? ((column as ColumnGrouping).children as ColumnRegular[])
                    : [column as ColumnRegular],
            ),
        [columns],
    );
    flatColumnsRef.current = flatColumns;

    function countHeaderRows(items: readonly (ColumnRegular | ColumnGrouping)[]): number {
        return Math.max(
            1,
            ...items.map((column) => {
                const children = (column as ColumnGrouping).children;
                return children?.length
                    ? 1 + countHeaderRows(children as (ColumnRegular | ColumnGrouping)[])
                    : 1;
            }),
        );
    }
    const headerRowCount = countHeaderRows(columns);
    const headerHeight = headerRowCount * rowHeight;
    const contentHeight = headerHeight + rows.length * rowHeight + 18;

    /**
     * Current visible rows (sorting and filters already applied).
     * Selection/paste/presence indexes are coordinates of visible rows,
     * so any index-based lookup must go here, not into the original rows.
     */
    const getVisibleRows = useCallback(async (): Promise<GridRow[]> => {
        return gridAdapter.getVisibleRows(rows);
    }, [gridAdapter, rows]);

    /** Keep the pinned copies' numbers in step with the rendered row order. */
    const syncPinnedRowNumbers = useCallback(async () => {
        const ids = pinnedRowIdsRef.current;
        const visible = await getVisibleRows();
        const idSet = new Set(ids);
        const positions: Record<string, number> = {};
        visible.forEach((row, index) => {
            if (idSet.has(row.id)) positions[row.id] = index + 1;
        });
        setPinnedRowNumbers((previous) => {
            const next: Record<string, number> = {};
            // A row hidden by the filter keeps its last known number: the pin
            // itself must survive filtering, so do not drop its entry.
            for (const [id, value] of Object.entries(previous)) {
                if (idSet.has(id)) next[id] = positions[id] ?? value;
            }
            for (const [id, value] of Object.entries(positions)) next[id] = value;
            const previousKeys = Object.keys(previous);
            const nextKeys = Object.keys(next);
            if (
                previousKeys.length === nextKeys.length &&
                nextKeys.every((key) => previous[key] === next[key])
            ) {
                return previous;
            }
            return next;
        });
    }, [getVisibleRows]);

    // Selected rows (row-number buttons) — we reflect them in presence too.
    const selectedRowsRange = useMemo(() => {
        if (selectedRowIds.length === 0) return null;
        const indexes = rows
            .map((row, index) => (selectedRowIdSet.has(row.id) ? index : -1))
            .filter((index) => index >= 0);
        if (indexes.length === 0) return null;
        return { min: indexes[0], max: indexes[indexes.length - 1] };
    }, [rows, selectedRowIdSet, selectedRowIds.length]);

    // Presence: report only the completed selection (not every drag event),
    // so live streaming doesn't break dragging and doesn't spam the room.
    // Debounce guarantees the send after release. The callback and computed
    // data stay in a ref, so the presence:update echo (members rebuilt on our
    // own client) doesn't cause repeated sends.
    const presenceInputRef = useRef({
        descriptorByKey,
        flatColumns,
        getVisibleRows,
        selectedRowIds: selectedRowIdSet,
        onSelectionChange,
    });
    presenceInputRef.current = {
        descriptorByKey,
        flatColumns,
        getVisibleRows,
        selectedRowIds: selectedRowIdSet,
        onSelectionChange,
    };
    useEffect(() => {
        const timer = setTimeout(() => {
            const {
                descriptorByKey,
                flatColumns,
                getVisibleRows,
                selectedRowIds,
                onSelectionChange,
            } = presenceInputRef.current;
            // Selection coordinates are displayed rows (sorting/filtering already
            // applied), so cell keys are computed from the visible source.
            void (async () => {
                const visible = await getVisibleRows();
                const rowIndexes: number[] = [];
                for (let index = 0; index < visible.length; index++) {
                    const row = visible[index];
                    if (row && selectedRowIds.has(row.id)) rowIndexes.push(index);
                }
                const coveredIndexes = rowIndexes.length
                    ? rowIndexes
                    : selectionRange
                      ? Array.from(
                            {
                                length:
                                    Math.min(selectionRange.y1, visible.length - 1) -
                                    selectionRange.y +
                                    1,
                            },
                            (_, offset) => selectionRange.y + offset,
                        ).filter((index) => index >= 0 && index < visible.length)
                      : [];
                // A focus on the trailing «добавить запись» placeholder row is not
                // a real selection: it carries no persistence keys and never blocks
                // others, so it must not appear in the footer status or in presence.
                const anyDataRow = coveredIndexes.some((index) => !visible[index]?.isPlaceholder);
                if (coveredIndexes.length > 0 && !anyDataRow) {
                    onSelectionChange?.({ label: null, cellKeys: [], detail: null });
                    return;
                }
                const firstIndex = rowIndexes[0];
                const lastIndex = rowIndexes[rowIndexes.length - 1];
                const described = selectionRange
                    ? describeSelection(
                          selectionRange,
                          flatColumns,
                          descriptorByKey,
                          visible.length,
                      )
                    : null;
                const label =
                    rowIndexes.length && firstIndex !== undefined && lastIndex !== undefined
                        ? firstIndex === lastIndex
                            ? `строка ${firstIndex + 1}`
                            : `строки ${firstIndex + 1}–${lastIndex + 1}`
                        : (described?.label ?? null);
                // Presence keys are canonical, not coordinate-based: users with
                // different visible column sets must still resolve the same cells.
                const canonicalKey = (row: GridRow, prop: string): string | undefined =>
                    row.canonicalCells?.[String(prop)] || undefined;
                const keys = rowIndexes.length
                    ? rowIndexes.flatMap((index) =>
                          selectionRowCellKeys(visible, index, index, flatColumns, canonicalKey),
                      )
                    : selectionCellKeys(selectionRange, visible, flatColumns, canonicalKey);
                // Row selection names rows only; the column details belong to a
                // cell range (the renovation plan behaves the same way).
                onSelectionChange?.({
                    label,
                    cellKeys: keys,
                    detail: rowIndexes.length ? null : (described?.detail ?? null),
                });
            })();
        }, PRESENCE_DEBOUNCE_MS);
        return () => clearTimeout(timer);
    }, [selectedRowsRange, selectionRange]);

    const {
        globalRange,
        selectionRangeRef,
        selectionInPinnedRowRef,
        updateSelectionRange,
        applyGridRange,
        clearGridSelection,
        selectAllCells,
    } = useGridSelectionState({
        flatColumns,
        rows,
        gridAdapter,
        getVisibleRows,
        setSelectionRange,
        setSelectedRowIds,
        rowSelectionAnchorRef,
    });

    /**
     * The display text of the selected range's anchor cell — the value a header
     * funnel uses to prefill its search/MIN control. Screen indexes go through
     * `getVisibleRows()` (sorting/filtering changes them), and a pinned-row or
     * placeholder selection is never a value to filter by.
     */
    const selectedCellSeed = useCallback(async (): Promise<string | null> => {
        const range = selectionRangeRef.current;
        if (!range || selectionInPinnedRowRef.current) return null;
        const prop = flatColumns[range.x]?.prop;
        if (prop === undefined || prop === null) return null;
        const visible = await getVisibleRows();
        const row = visible[range.y];
        if (!row || row.isPlaceholder || row.isDeleted) return null;
        const display = facetDisplay(facetText(String(prop), row));
        return display && display !== "" ? display : null;
    }, [facetText, flatColumns, getVisibleRows, selectionInPinnedRowRef, selectionRangeRef]);

    const handleRowNumberClick = useCallback(
        (event: MouseEvent, rowIndex: number, id: string) => {
            event.preventDefault();
            event.stopPropagation();
            const modifiers = event.ctrlKey || event.metaKey;
            // Clear the cell range BEFORE the row selection state updates:
            // selectedRowIds is a columns dependency, so the row click rebuilds
            // the columns and revo-grid captures the still-live focus into
            // pendingColumnFocusRestore — which would then resurrect a
            // single-cell range on the next render, keeping the border visible.
            if (event.shiftKey && !modifiers) {
                const anchor = rowSelectionAnchorRef.current ?? rowIndex;
                const start = Math.min(anchor, rowIndex);
                const end = Math.max(anchor, rowIndex);
                // Row indexes are screen coordinates: under sorting/filtering
                // they map through the visible source, not the original rows
                // (same landmine as paste/copy).
                void (async () => {
                    const visible = await getVisibleRows();
                    clearGridSelection();
                    setSelectedRowIds(
                        visible
                            .slice(start, end + 1)
                            .map((row) => row.id)
                            .filter(Boolean),
                    );
                })();
                return;
            }
            if (modifiers) {
                const next = new Set(selectedRowIdSet);
                if (next.has(id)) {
                    next.delete(id);
                    rowSelectionAnchorRef.current = null;
                } else {
                    next.add(id);
                    rowSelectionAnchorRef.current = rowIndex;
                }
                clearGridSelection();
                setSelectedRowIds([...next]);
                return;
            }
            rowSelectionAnchorRef.current = rowIndex;
            clearGridSelection();
            setSelectedRowIds([id]);
        },
        [clearGridSelection, getVisibleRows, selectedRowIdSet],
    );

    const rowHeaders = useMemo<RowHeaders>(
        () => ({
            prop: "__rowNumber",
            size: ROW_HEADER_WIDTH,
            columnTemplate: (h: HyperFunc<VNode>) =>
                // The corner draws two nodes (the «№» and its funnel); the
                // row-header template type only declares single-node overloads.
                (h as unknown as (...args: unknown[]) => VNode)(
                    "span",
                    { class: "report-row-header__heading-wrap" },
                    h("span", { class: "report-row-header__heading" }, "№"),
                    // The «№» corner opens the shared «Перейти к строке/столбцу»
                    // popover — the same component the renovation plan uses, so
                    // every table navigates the same way. The funnel itself is
                    // painted by CSS (`--filter-icon`): one glyph for every
                    // filter affordance in the app.
                    h("button", {
                        type: "button",
                        class: "report-row-header__filter-button",
                        "aria-label": "Перейти к строке",
                        onMouseDown: (event: MouseEvent) => event.stopPropagation(),
                        onClick: (event: MouseEvent) => {
                            event.preventDefault();
                            event.stopPropagation();
                            const host = (event.currentTarget as HTMLElement).parentElement;
                            if (!host) return;
                            openGoToRef.current?.(host.getBoundingClientRect());
                        },
                    }),
                ),
            columnProperties: () => ({
                className: {
                    "report-row-header": true,
                    "report-row-header--heading": true,
                },
            }),
            cellProperties: ({ model }) => {
                const row = model as GridRow;
                const sourceId = row.__pinnedCopy ? row.__pinSourceId : row.id;
                return {
                    className: {
                        "report-row-header": true,
                        "report-row-header--selected":
                            !row.__pinnedCopy && selectedRowIdSet.has(row.id),
                        "report-row-header--summary": row.id === SUMMARY_ROW_ID,
                        "report-row-header--pinned-copy": row.__pinnedCopy === true,
                    },
                    // The row menu needs the row behind the cell. Real rows are
                    // addressed by their own id; a pinned copy points at the
                    // source row it mirrors. The «＋» placeholder is not a row.
                    "data-row-id": row.isPlaceholder ? undefined : sourceId,
                    "data-pinned-copy": row.__pinnedCopy === true ? "true" : undefined,
                };
            },
            cellTemplate: (h: HyperFunc<VNode>, { rowIndex, model }) => {
                const row = model as GridRow;
                // The pinned summary row shows no row number.
                if (row.id === SUMMARY_ROW_ID) {
                    return h("span", { class: "report-row-header__summary" });
                }
                const isCopy = row.__pinnedCopy === true;
                // The go-to popover clamps to the running row number. A pinned
                // copy is not part of the main source and must not move it.
                if (!row.isPlaceholder && !isCopy) visibleRowCountRef.current = rowIndex + 1;
                const selected = !isCopy && selectedRowIdSet.has(row.id);
                // A tree grid trims collapsed descendants out of the visible
                // source. Numbers there belong to the ORIGINAL row, so the row
                // below a collapsed branch keeps its number instead of shifting.
                const number = isCopy
                    ? (row.__pinNumber ?? rowIndex + 1)
                    : (row.__sourceRowNumber ?? rowIndex + 1);
                // The trailing «добавить запись» row shows «+» instead of a
                // number — same as the renovation plan grid.
                return h(
                    "button",
                    {
                        type: "button",
                        class: {
                            "report-row-header__button": true,
                            "report-row-header__button--selected": selected,
                            "report-row-header__button--pinned-copy": isCopy,
                        },
                        title: row.isPlaceholder
                            ? "Добавить строку"
                            : isCopy
                              ? `Закреплённая строка ${number}`
                              : selected
                                ? `Снять выделение строки ${number}`
                                : `Выделить строку ${number}`,
                        onMouseDown: (event: MouseEvent) => {
                            event.stopPropagation();
                        },
                        onClick: (event: MouseEvent) => {
                            event.stopPropagation();
                            if (isCopy) return;
                            handleRowNumberClick(event, rowIndex, row.id);
                        },
                    },
                    row.isPlaceholder ? "+" : String(number),
                );
            },
        }),
        [selectedRowIdSet, handleRowNumberClick],
    );

    // RevoGrid draws its own header (the plan replaces it with an overlay), so
    // the filter funnels have to come through the grid's API: `columnTemplate`
    // is what makes RevoGrid render a `.rv-filter` button, and the grid's
    // `.hasFilter` prop paints it as active. Both are re-applied whenever the
    // active filter set changes — `updateColumns` is the public way to change a
    // column after render.
    useEffect(() => {
        const grid = gridRef.current;
        if (!grid) return;
        void (async () => {
            const current = (await gridAdapter.getColumns()) as (ColumnRegular | ColumnGrouping)[];
            const changed: ColumnRegular[] = [];
            const walk = (column: ColumnRegular | ColumnGrouping) => {
                const leaves = (column as ColumnGrouping).children?.length
                    ? ((column as ColumnGrouping).children as ColumnRegular[])
                    : [column as ColumnRegular];
                for (const leaf of leaves) {
                    if (!descriptorByKey.has(String(leaf.prop))) continue;
                    if (descriptorByKey.get(String(leaf.prop))?.kind === "calculated") continue;
                    const active = columnFilters?.[String(leaf.prop)] !== undefined;
                    if (Boolean(leaf.hasFilter) === active) continue;
                    leaf.hasFilter = active;
                    changed.push(leaf);
                }
            };
            for (const column of current) walk(column);
            if (changed.length > 0) await grid.updateColumns(changed);
        })();
    }, [columnFilters, descriptorByKey]);

    useEffect(() => {
        onSelectedRowsChange({
            ids: selectedRowIds,
            wholeRows: true,
        });
    }, [onSelectedRowsChange, selectedRowIds]);

    const { canEditDescriptor, beforeEditStart, beforeEdit, beforeRangeEdit } = useGridEditGuards({
        section,
        readOnly,
        keycloakEnabled,
        descriptorByKey,
        editableKeys,
        assets,
        deliveryBases,
        rows,
        remoteLocks,
        remotePresence,
        activeLeaseRef,
        onLockedCellEdit,
        onAcquireLease,
        onValidationError,
        onPasteSkipped,
    });

    const canPasteRange = useCallback(
        (range: RangeArea | null, source: GridRow[]): boolean => {
            if (!range || readOnly || selectionInPinnedRowRef.current) return false;
            for (let y = range.y; y <= Math.min(range.y1, source.length - 1); y++) {
                const row = source[y];
                if (!row) continue;
                for (let x = range.x; x <= range.x1; x++) {
                    const column = flatColumns[x] as ColumnRegular | undefined;
                    if (!column) continue;
                    const descriptor = descriptorByKey.get(String(column.prop));
                    if (!descriptor || !editableKeys.has(descriptor.key)) continue;
                    if (!canEditDescriptor(descriptor, row)) continue;
                    const canonicalKey = row.canonicalCells?.[descriptor.key];
                    if (
                        canonicalKey &&
                        (remoteLocks.has(canonicalKey) || remotePresence.has(canonicalKey))
                    )
                        continue;
                    return true;
                }
            }

            return false;
        },
        // `canEditDescriptor` closes only over props that are already listed
        // below; adding the function itself would recreate this callback on
        // every render and thrash the canPaste effect.
        // oxlint-disable-next-line react-hooks/exhaustive-deps
        [descriptorByKey, editableKeys, flatColumns, readOnly, remoteLocks, remotePresence],
    );

    useEffect(() => {
        // Selection is in displayed-row coordinates — check against the visible
        // source (sorting/filtering already applied).
        //
        // The result is a BOOLEAN, so it is compared before it is stored: the
        // selection range object is rebuilt by the grid on every focus pass, and
        // an unconditional `setCanPaste` re-rendered on each of those passes until
        // React stopped it («Maximum update depth exceeded»).
        const epoch = createGridEpoch();
        const token = epoch.next();
        void (async () => {
            const source = await getVisibleRows();
            if (!epoch.isCurrent(token)) return;
            const next = canPasteRange(selectionRange, source);
            setCanPaste((previous) => (previous === next ? previous : next));
        })();
        return () => {
            epoch.next();
        };
    }, [canPasteRange, getVisibleRows, selectionRange]);

    // One stable object per STATE change, not per render: the owner stores what it
    // receives, and a fresh object on every render is the loop React reports.
    // The callbacks are read through a ref, because they are declared below.
    const clipboardRef = useRef<{ copy: () => void; paste: () => void }>({
        copy: () => {},
        paste: () => {},
    });
    const canCopy =
        selectedRowIds.length > 0 ||
        (selectionRange !== null &&
            selectionRange.x1 >= selectionRange.x &&
            selectionRange.y1 >= selectionRange.y);
    const clipboardActions = useMemo(
        () => ({
            canPaste,
            canCopy,
            onCopy: () => clipboardRef.current.copy(),
            onPaste: () => clipboardRef.current.paste(),
        }),
        [canCopy, canPaste],
    );
    useEffect(() => {
        onClipboardStateChange?.(clipboardActions);
    }, [clipboardActions, onClipboardStateChange]);

    function afterEdit(event: CustomEvent<BeforeSaveDataDetails | Record<string, unknown>>) {
        const edits = extractEdits(
            event.detail,
            editableKeys,
            descriptorByKey,
            rowValuesRef.current,
        );
        const releaseKeys: string[] = [];
        const isRangeSave =
            "data" in event.detail &&
            !Array.isArray((event.detail as { data?: unknown }).data) &&
            (event.detail as { prop?: unknown }).prop === undefined;
        if (isRangeSave) {
            const models = (event.detail as { models?: GridRow[] }).models ?? [];
            for (const [rowIndex, patch] of Object.entries(
                event.detail.data as Record<string, Record<string, unknown>>,
            )) {
                const previous = models[Number(rowIndex)] as GridRow | undefined;
                const row = (previous ?? patch) as GridRow;
                if (!row?.id || row.isDeleted) continue;
                for (const field of Object.keys(patch)) {
                    if (!editableKeys.has(field)) continue;
                    const key = row.canonicalCells?.[field];
                    if (key) releaseKeys.push(key);
                }
            }
        } else {
            const row = event.detail.model as GridRow;
            const key = row.canonicalCells?.[String(event.detail.prop)];
            if (key) releaseKeys.push(key);
        }
        void (async () => {
            try {
                let ok = true;
                if (edits.updates.length) {
                    ok = await onCommit(translateUpdates(section, edits.updates, assets));
                }
                if (ok && Object.keys(edits.placeholderPatch).length) {
                    ok = await onPlaceholderCommit(
                        translatePlaceholderPatch(section, edits.placeholderPatch, assets),
                    );
                }
                if (!ok) onCommitFailed?.();
            } finally {
                activeLeaseRef.current = null;
                onReleaseLease?.(releaseKeys);
            }
        })();
    }

    const refreshHorizontalScrollbar = useCallback(async () => {
        const grid = gridRef.current;
        if (!grid) return;
        measureVerticalScrollbarLane();
        const size = await gridAdapter.getContentSize();
        const verticalScroller = verticalScrollRef.current;
        const scrollbarGutter = verticalScroller
            ? verticalScroller.offsetWidth - verticalScroller.clientWidth
            : 0;
        // `getContentSize().x` measures the DATA columns only — the row-header
        // column («№», `rowHeaders.size`) is rendered beside them. The external
        // strip must span both, or its scroll range stops one row-header width
        // short of the table's right edge and the last column can never be
        // scrolled fully into view (live DOM: header 3770, row header 52).
        const header = grid.querySelector(".rgCol revogr-header") as HTMLElement | null;
        // In a VIRTUALIZED grid the rendered header can be only as wide as the
        // visible viewport even when many more columns exist (e.g. «Мэппинги»:
        // header 990 px, content 2010 px). Taking `max` keeps the external
        // scrollbar from disappearing exactly when the table needs it most.
        const dataWidth = Math.max(header?.offsetWidth ?? 0, size.x);
        // The grid keeps a small right gutter inside the shell so the service
        // reveal button (centred on the table's right boundary) never reaches
        // the shell edge / vertical scrollbar. The viewport is that much
        // narrower, so the strip's spacer must GROW by the same gutter —
        // otherwise its scroll range stops short of the last column.
        const shell = shellRef.current;
        const rightGutter = shell
            ? Number.parseFloat(getComputedStyle(shell).getPropertyValue("--grid-right-gutter")) ||
              0
            : 0;
        const width = dataWidth + ROW_HEADER_WIDTH + scrollbarGutter + rightGutter;
        setHorizontalContentWidth(width);
        setHasHorizontalOverflow(width > (shell?.clientWidth ?? 0));
    }, [measureVerticalScrollbarLane]);

    // Live column resize. revo-grid's own handle commits the width only on
    // pointer-up (its ResizeDirective forwards `onResize` for the `end` event
    // alone), so the boundary jumped only after release. Here we drive the drag
    // ourselves and route it through the SAME state the columns memo reads: the
    // new width lands in `resizedWidthsRef` and `widthsVersion` is bumped on every
    // pointermove, so the `columns` memo rebuilds and revo-grid re-renders the
    // header (group headers included) live — exactly like the renovation plan's
    // overlay. Calling `grid.updateColumns` instead left nested group headers stale,
    // so the boundary did not move.
    useEffect(() => {
        const shell = shellRef.current;
        if (!shell) return;
        type ResizeTarget = {
            prop: string;
            startWidth: number;
            minWidth: number;
            maxWidth: number;
        };
        let drag: { targets: ResizeTarget[]; startX: number } | null = null;
        // `grid.columns` carries the grouping shape too (a group has children),
        // so narrow it the way the flatColumns memo above does.
        const leavesOf = (columns: (ColumnRegular | ColumnGrouping)[]) =>
            columns.flatMap((column) =>
                (column as ColumnGrouping).children?.length
                    ? ((column as ColumnGrouping).children as ColumnRegular[])
                    : [column as ColumnRegular],
            );
        const toTarget = (leaf: ColumnRegular, startWidth?: number): ResizeTarget => ({
            prop: String(leaf.prop),
            startWidth:
                typeof startWidth === "number" && startWidth > 0
                    ? startWidth
                    : typeof leaf.size === "number"
                      ? leaf.size
                      : 150,
            minWidth: typeof leaf.minSize === "number" ? leaf.minSize : 40,
            maxWidth: typeof leaf.maxSize === "number" ? leaf.maxSize : Number.POSITIVE_INFINITY,
        });
        /**
         * Resolve the dragged boundary to the columns it resizes.
         *
         * Geometry is not a reliable lookup here: header cells are positioned
         * per viewport (`translateX` is relative to the pinned or main strip),
         * while a flat column list starts at the first grid column. The first
         * column of the main viewport therefore translates to 0 — the same
         * offset as the first pinned column — so a cumulative-width match sent
         * every main-viewport boundary to the leftmost pinned column (dragging
         * «Потребление»'s edge resized «Сырьевая позиция»). The DOM already
         * names the column (`data-prop` on the title span) and the group
         * (`data-group` on a grouping cell); resolve from those instead.
         *
         * A leaf resizes itself. A grouping cell distributes the delta over
         * its children, matching RevoGrid's own group-boundary behaviour.
         */
        const resolveTargets = (handle: Element): ResizeTarget[] | null => {
            const grid = gridRef.current;
            const cell = handle.closest(".rgHeaderCell") as HTMLElement | null;
            if (!grid || !cell) return null;
            const columnTree = (grid.columns ?? []) as (ColumnRegular | ColumnGrouping)[];
            const prop = cell.querySelector("[data-prop]")?.getAttribute("data-prop") ?? null;
            if (prop !== null) {
                const leaf = leavesOf(columnTree).find((column) => String(column.prop) === prop);
                // The rendered cell width is the live width: `leaf.size` can be
                // a render behind while the previous drag is settling.
                return leaf ? [toTarget(leaf, cell.offsetWidth)] : null;
            }
            const group = cell.getAttribute("data-group");
            if (!group) return null;
            const grouping = columnTree.find(
                (column): column is ColumnGrouping =>
                    ((column as ColumnGrouping).children?.length ?? 0) > 0 &&
                    (column as ColumnGrouping).name === group,
            );
            const targets = (grouping?.children ?? []).flatMap((child) =>
                ((child as ColumnGrouping).children?.length ?? 0) > 0
                    ? ((child as ColumnGrouping).children as ColumnRegular[]).map((leaf) =>
                          toTarget(leaf),
                      )
                    : [toTarget(child as ColumnRegular)],
            );
            return targets.length > 0 ? targets : null;
        };
        const onPointerDown = (event: PointerEvent) => {
            const target = event.target as Element | null;
            if (!target || !target.classList.contains("resizable-r")) return;
            const targets = resolveTargets(target);
            if (!targets) return;
            event.preventDefault();
            event.stopPropagation();
            drag = { targets, startX: event.clientX };
            document.body.style.cursor = "ew-resize";
        };
        const onPointerMove = (event: MouseEvent) => {
            if (!drag) return;
            const delta = event.clientX - drag.startX;
            const count = drag.targets.length;
            for (const [index, target] of drag.targets.entries()) {
                // A group moves its right edge by the pointer distance: the
                // per-column shares must add up to `delta` exactly, or the
                // boundary drifts away from the cursor (rounding each share
                // independently loses up to half a pixel per column).
                const share =
                    count === 1
                        ? delta
                        : Math.round(((index + 1) * delta) / count) -
                          Math.round((index * delta) / count);
                const next = Math.round(
                    Math.min(target.maxWidth, Math.max(target.minWidth, target.startWidth + share)),
                );
                resizedWidthsRef.current.set(columnWidthKey(widthKeySection, target.prop), next);
            }
            setWidthsVersion((version) => version + 1);
        };
        const onPointerUp = () => {
            if (!drag) return;
            document.body.style.cursor = "";
            // One log per finished drag so the operator can copy exact widths
            // from DevTools and hand them over as new defaults. No per-frame
            // logging: a single drag emits dozens of pointermove events.
            console.log(
                "[column-resize]",
                JSON.stringify({
                    section: widthKeySection,
                    columns: drag.targets.map((target) => ({
                        prop: target.prop,
                        width:
                            resizedWidthsRef.current.get(
                                columnWidthKey(widthKeySection, target.prop),
                            ) ?? target.startWidth,
                    })),
                }),
            );
            persistColumnWidths(sortingScope, widthKeySection, resizedWidthsRef.current);
            drag = null;
            void refreshHorizontalScrollbar();
        };
        shell.addEventListener("pointerdown", onPointerDown, true);
        window.addEventListener("pointermove", onPointerMove);
        window.addEventListener("pointerup", onPointerUp);
        window.addEventListener("pointercancel", onPointerUp);
        return () => {
            shell.removeEventListener("pointerdown", onPointerDown, true);
            window.removeEventListener("pointermove", onPointerMove);
            window.removeEventListener("pointerup", onPointerUp);
            window.removeEventListener("pointercancel", onPointerUp);
        };
    }, [refreshHorizontalScrollbar, sortingScope, widthKeySection]);
    const getExportState = useCallback(async (): Promise<DataGridState> => {
        const grid = gridRef.current;
        if (!grid) {
            return {
                mergeRows: !mergesSuppressed,
                columns: exportColumnsFromGrid(
                    section,
                    showAssetColumn,
                    showServiceColumns,
                    [],
                    keycloakEnabled,
                    columnDescriptors,
                ),
                rowIds: rows
                    .filter((row) => !row.isPlaceholder && !row.isDeleted)
                    .map((row) => row.id),
            };
        }
        const [currentColumns, currentRows] = await Promise.all([
            gridAdapter.getColumns(),
            gridAdapter.getVisibleRows(rows),
        ]);
        return {
            mergeRows: !mergesSuppressed,
            columns: exportColumnsFromGrid(
                section,
                showAssetColumn,
                showServiceColumns,
                currentColumns as (ColumnRegular | ColumnGrouping)[],
                keycloakEnabled,
                columnDescriptors,
            ),
            rowIds: (currentRows as GridRow[])
                .filter((row) => !row.isPlaceholder && !row.isDeleted)
                .map((row) => row.id),
        };
    }, [
        columnDescriptors,
        gridAdapter,
        keycloakEnabled,
        mergesSuppressed,
        rows,
        section,
        showAssetColumn,
        showServiceColumns,
    ]);

    const lastStatsRef = useRef<GridViewStats | null>(null);

    /**
     * Keep each funnel's `is-active` state in step with the stored filters.
     *
     * The header template is built from the columns (which do not change when a
     * filter is applied), so the marker is written onto the rendered buttons —
     * the same class the plan's overlay buttons carry, which keeps a filtered
     * column's funnel permanently visible.
     */
    useEffect(() => {
        const grid = gridRef.current;
        if (!grid || !filteringEnabled) return;
        for (const button of grid.querySelectorAll<HTMLElement>(".header-filter-button")) {
            const prop = button.getAttribute("data-prop");
            const active = prop !== null && columnFilters?.[prop] !== undefined;
            button.classList.toggle("is-active", active);
        }
    }, [columnFilters, filteringEnabled, rows]);

    /**
     * Place the funnel overlays from the header cells' real rects.
     *
     * Called on the FRAME AFTER a scroll/resize: RevoGrid emits `viewportscroll`
     * before it re-lays the header out, so measuring inside the handler would
     * copy the previous position (that is what broke the first attempt at this
     * overlay).
     */
    const measureFunnels = useCallback(() => {
        const grid = gridRef.current;
        const layer = funnelLayerRef.current;
        if (!grid || !layer || !filteringEnabled) return;
        const { positions: next, top, bottom } = collectFunnelPositions(grid, descriptorByKey);
        if (Number.isFinite(top)) {
            layer.style.top = `${Math.round(top)}px`;
            layer.style.height = `${Math.round(bottom - top)}px`;
        }
        // The overlay is positioned from raw rects, which wobble by less than a
        // pixel between frames: writing an identical list every time re-rendered
        // the grid, and the re-render measured again — an endless update loop.
        setFunnels((previous) => (sameFunnelPositions(previous, next) ? previous : next));
    }, [descriptorByKey, filteringEnabled]);

    /**
     * Grow the header row when a column gets narrow enough for its label to
     * wrap, and follow «Сузить строки» (rowHeight). RevoGrid sizes `.header-rgRow`
     * from `--rg-theme-header-height`, so setting that variable also moves the
     * data viewport down (verified in the browser); a plain CSS height override
     * would overlap the first data row. The base must be `rowHeight`, otherwise
     * the data rows shrink while the header keeps its old height. Cells marked
     * `report-header-cell--rowspan` already span both header rows, so their wrap
     * is ignored — otherwise scrolling away from the pinned left columns changed
     * the height mid-view.
     */
    const measureHeaderHeight = useCallback(() => {
        const grid = gridRef.current;
        if (!grid) return;
        // Measure the LABEL in a hidden probe with the real remaining width:
        // the filter funnel and the sort indicator share the header cell, so
        // they take space away from the text and change where it wraps. Never
        // read the header's own scrollHeight — resetting it to measure would
        // restart the height transition on every observer tick.
        const probe = document.createElement("div");
        probe.style.position = "fixed";
        probe.style.visibility = "hidden";
        probe.style.pointerEvents = "none";
        probe.style.whiteSpace = "normal";
        probe.style.overflowWrap = "anywhere";
        probe.style.wordBreak = "normal";
        document.body.append(probe);
        let lines = 1;
        for (const cell of grid.querySelectorAll("revogr-header .rgHeaderCell")) {
            if (!(cell instanceof HTMLElement) || !shouldMeasureHeaderWrap(cell)) continue;
            const content = cell.querySelector(".header-content");
            const label = content?.textContent?.trim() ?? "";
            if (!label || !content) continue;
            const style = getComputedStyle(content);
            probe.style.fontFamily = style.fontFamily;
            probe.style.fontSize = style.fontSize;
            probe.style.fontWeight = style.fontWeight;
            probe.style.lineHeight = style.lineHeight;
            // `.header-controls` is absolutely positioned at the right edge;
            // only its children (funnel / sort glyphs) take space from the
            // label. The label ALSO loses `.header-content`'s own padding —
            // ignoring those 9px made a visibly two-line header count as one.
            const controls = cell.querySelector(".header-controls");
            const controlsWidth = controls
                ? [...controls.children].reduce(
                      (sum, child) => sum + (child as HTMLElement).getBoundingClientRect().width,
                      0,
                  )
                : 0;
            // The funnel is revealed on hover, so it is usually invisible (and
            // zero-width) while we measure. Reserve its 15px for every
            // filterable column — otherwise a label fits until the pointer
            // arrives and only then wraps, with no height change.
            const prop = cell.querySelector("[data-prop]")?.getAttribute("data-prop") ?? "";
            const hasFilter = filteringEnabled && descriptorByKey.has(prop);
            // `.report-header__title` adds 12px of right padding while its
            // funnel is open, and that is when the label wraps.
            const reserved = controlsWidth + (hasFilter ? 12 : 0);
            const padding =
                Number.parseFloat(style.paddingLeft) + Number.parseFloat(style.paddingRight);
            const available = cell.clientWidth - padding - reserved;
            if (available <= 0) continue;
            probe.style.width = `${available}px`;
            probe.textContent = label;
            const lineHeight = Number.parseFloat(style.lineHeight) || 13.57;
            // A single line measures a fraction taller than line-height;
            // subtract a pixel so it does not count as two lines.
            lines = Math.max(
                lines,
                Math.ceil((probe.getBoundingClientRect().height - 1) / lineHeight),
            );
        }
        probe.remove();
        const next = `${headerHeightForLines(lines, rowHeight)}px`;
        if (grid.style.getPropertyValue("--rg-theme-header-height") !== next) {
            grid.style.setProperty("--rg-theme-header-height", next);
        }
    }, [descriptorByKey, filteringEnabled, rowHeight]);

    /** Re-measure on the frame after the grid has settled. */
    const scheduleFunnelMeasure = useCallback(() => {
        window.requestAnimationFrame(() => {
            window.requestAnimationFrame(() => {
                measureFunnels();
                measureHeaderHeight();
            });
        });
    }, [measureFunnels, measureHeaderHeight]);

    /**
     * Place the hidden-column expand buttons from the live column widths.
     *
     * The button stands at the LEFT edge of a maximal hidden block: the sum of
     * the visible columns before it (hidden ones take no width), with the row
     * header offset. `anchor` is the header level the block was hidden from —
     * a leaf starts under the group row, a whole group at the very top. The
     * horizontal scrollbar is subtracted because the layer is outside the
     * scrolled content.
     */
    const measureUnhide = useCallback(() => {
        const grid = gridRef.current;
        const layer = unhideLayerRef.current;
        const shell = shellRef.current;
        if (!grid || !layer || !shell) return;
        const shellRect = shell.getBoundingClientRect();
        let headerTop = Number.POSITIVE_INFINITY;
        for (const cell of grid.querySelectorAll(".rgHeaderCell")) {
            const rect = cell.getBoundingClientRect();
            if (rect.width > 0 && rect.height > 0) headerTop = Math.min(headerTop, rect.top);
        }
        if (!Number.isFinite(headerTop)) {
            setUnhideButtons((previous) => (previous.length > 0 ? [] : previous));
            return;
        }
        const layerTop = Math.round(headerTop - shellRect.top);
        layer.style.top = `${layerTop}px`;
        layer.style.height = `${headerRowCount * rowHeight}px`;
        const scrollLeft = horizontalScrollRef.current?.scrollLeft ?? 0;
        const widthByKey = new Map(
            dataDescriptors.map((descriptor) => [
                descriptor.key,
                resizedWidthsRef.current.get(columnWidthKey(widthKeySection, descriptor.key)) ??
                    descriptor.width,
            ]),
        );
        const orderedKeys = dataDescriptors.map((descriptor) => descriptor.key);
        const indexByKey = new Map(orderedKeys.map((key, index) => [key, index]));
        const entryFor = (prop: string): HiddenColumnEntry | null => {
            const index = indexByKey.get(prop);
            const descriptor = index === undefined ? undefined : dataDescriptors[index];
            return descriptor
                ? {
                      number: (index ?? 0) + 1,
                      path: [...(descriptor.path ?? []), descriptor.label],
                  }
                : null;
        };
        const next: typeof unhideButtons = [];
        for (const block of hiddenBlocks) {
            const first = block.props[0];
            if (!first) continue;
            const firstIndex = indexByKey.get(first) ?? 0;
            let left = 52;
            for (let index = 0; index < firstIndex; index += 1) {
                const key = orderedKeys[index];
                if (key !== undefined && effectiveHidden[key] === undefined) {
                    left += widthByKey.get(key) ?? 0;
                }
            }
            // Prefer the live header-cell edge: it already includes the row
            // header and the exact horizontal scroll, without the scrollbar's
            // width rounding.
            const previous = orderedKeys
                .slice(0, firstIndex)
                .reverse()
                .find((key) => effectiveHidden[key] === undefined);
            const previousCell =
                previous === undefined
                    ? null
                    : grid
                          .querySelector(`.rgHeaderCell [data-prop="${previous}"]`)
                          ?.closest(".rgHeaderCell");
            if (previousCell instanceof HTMLElement) {
                left = previousCell.getBoundingClientRect().right - shellRect.left;
            } else {
                left -= scrollLeft;
            }
            const anchor = Math.max(0, Math.min(block.anchor, headerRowCount - 1));
            next.push({
                key: `${block.priority}:${block.props.join("|")}`,
                props: block.props,
                entries: block.props
                    .map(entryFor)
                    .filter((entry): entry is HiddenColumnEntry => entry !== null),
                left: Math.round(left),
                top: anchor * rowHeight,
                label: `Показать скрытые столбцы (${block.props.length})`,
                service: false,
                // A column hidden LATER wins the pointer over a neighbouring
                // button at the same boundary; the service «+» stays lowest.
                priority: block.priority + 1,
            });
        }
        if (!showServiceColumns && onServiceColumnsChange) {
            let left = ROW_HEADER_WIDTH;
            for (const key of orderedKeys) {
                if (effectiveHidden[key] === undefined) left += widthByKey.get(key) ?? 0;
            }
            const last = [...orderedKeys]
                .reverse()
                .find((key) => effectiveHidden[key] === undefined);
            const lastCell =
                last === undefined
                    ? null
                    : grid
                          .querySelector(`.rgHeaderCell [data-prop="${last}"]`)
                          ?.closest(".rgHeaderCell");
            if (lastCell instanceof HTMLElement) {
                left = lastCell.getBoundingClientRect().right - shellRect.left;
            } else {
                left -= scrollLeft;
            }
            // Centre the service reveal button ON the TABLE's right boundary —
            // the right edge of the last column — like every hidden-block
            // button is centred on its left edge and like the «Ремонт» plan.
            // It is deliberately NOT attached to the viewport/scrollbar: the
            // anchor scrolls with the table and can move off-screen when the
            // last column does.
            // The anchor itself applies translateX(-50%).
            next.push({
                key: "__service__",
                props: [],
                entries: SERVICE_DESCRIPTORS.map((descriptor, index) => ({
                    number: dataDescriptors.length + index + 1,
                    path: [descriptor.label],
                })),
                // Centred ON the table's right boundary by CSS
                // (`translateX(-50%)`): the button's midpoint sits exactly on
                // the last column's right edge, matching the hidden-block
                // buttons that centre on a block's left edge.
                left: Math.round(left),
                top: 0,
                label: "Показать служебные столбцы",
                service: true,
                priority: 0,
            });
        }
        setUnhideButtons((previous) => (sameUnhideButtons(previous, next) ? previous : next));
    }, [
        dataDescriptors,
        effectiveHidden,
        headerRowCount,
        hiddenBlocks,
        onServiceColumnsChange,
        rowHeight,
        showServiceColumns,
        widthKeySection,
    ]);

    const scheduleUnhideMeasure = useCallback(() => {
        window.requestAnimationFrame(() => {
            window.requestAnimationFrame(() => measureUnhide());
        });
    }, [measureUnhide]);

    useEffect(() => {
        const epoch = createGridEpoch();
        const token = epoch.next();
        let attempts = 0;
        let lastCount = -1;
        const tick = () => {
            if (!epoch.isCurrent(token)) return;
            measureUnhide();
            const count = gridRef.current?.querySelectorAll(".rgHeaderCell").length ?? 0;
            attempts += 1;
            const settled = count === lastCount && count > 0;
            lastCount = count;
            if (!settled && attempts < 40) window.setTimeout(tick, 100);
        };
        tick();
        return () => {
            epoch.next();
        };
    }, [columns, measureUnhide, rowHeight, showServiceColumns]);

    /**
     * Right-click on a header: a leaf hides one column, a grouping cell hides
     * every (non-fixed) leaf under it. Fixed columns have no menu — they are the
     * table's identity and stay.
     */
    const openHeaderMenu = useCallback(
        (event: ReactMouseEvent<HTMLDivElement>) => {
            const path = event.nativeEvent.composedPath?.() ?? [];
            const cell = path.find(
                (node): node is HTMLElement =>
                    node instanceof HTMLElement && node.classList.contains("rgHeaderCell"),
            );
            if (!cell) return;
            const leaf = cell.querySelector("[data-prop]")?.getAttribute("data-prop") ?? null;
            let targets: string[] = [];
            let level = 0;
            let service = false;
            if (leaf !== null) {
                if (serviceKeys.has(leaf)) {
                    if (!onServiceColumnsChange) return;
                    targets = [leaf];
                    service = true;
                } else {
                    // The leaf starts at the BOTTOM of its group path, but a
                    // standalone column (no groups) takes the whole header
                    // height and starts at level 0. Hard-coding 1 kept a
                    // standalone neighbour from lifting a hidden block's
                    // button to its real header level.
                    targets = [leaf];
                    level = descriptorByKey.get(leaf)?.path?.length ?? 0;
                }
            } else {
                const groupNames = [
                    ...new Set(
                        descriptors
                            .map((descriptor) => descriptor.path?.[0])
                            .filter((name): name is string => Boolean(name)),
                    ),
                ];
                const text = cell.textContent?.trim() ?? "";
                const group =
                    cell.getAttribute("data-group") ??
                    groupNames.find((name) => text.includes(name)) ??
                    null;
                if (!group) return;
                targets = dataDescriptors
                    .filter(
                        (descriptor) =>
                            descriptor.path?.[0] === group &&
                            effectiveHidden[descriptor.key] === undefined &&
                            !serviceKeys.has(descriptor.key),
                    )
                    .map((descriptor) => descriptor.key);
                if (targets.length === 0) return;
                level = 0;
            }
            event.preventDefault();
            event.stopPropagation();
            const items = columnMenuItems({
                targets,
                level,
                pinnedKeys,
                service,
                onHide: (props, targetLevel) => {
                    // Clear the range BEFORE the columns rebuild: the rebuild
                    // captures the live focus, and `clearFocus` afterwards only
                    // removes what the overlay is about to restore. A selection
                    // left in a hidden column has no cell to paint on.
                    clearGridSelection();
                    hide(props, targetLevel);
                },
                onPin: (props) => {
                    clearGridSelection();
                    setPinnedMany(props, true);
                    show(props);
                },
                onUnpin: (props) => {
                    clearGridSelection();
                    setPinnedMany(props, false);
                },
                onHideService: () => {
                    clearGridSelection();
                    onServiceColumnsChange?.(false);
                },
            });
            if (items.length === 0) return;
            setGridMenuOpen(true);
            setGridMenu({ x: event.clientX, y: event.clientY, items });
        },
        [
            clearGridSelection,
            dataDescriptors,
            descriptors,
            effectiveHidden,
            hide,
            onServiceColumnsChange,
            pinnedKeys,
            serviceKeys,
            setPinnedMany,
            show,
        ],
    );

    const setRowPinned = useCallback(
        (rowId: string, pinned: boolean, number?: number) => {
            setPinnedRowIds((previous) => {
                if (pinned) return previous.includes(rowId) ? previous : [...previous, rowId];
                return previous.filter((id) => id !== rowId);
            });
            setPinnedRowSnapshots((previous) => {
                if (!pinned) {
                    if (previous[rowId] === undefined) return previous;
                    const next = { ...previous };
                    delete next[rowId];
                    return next;
                }
                const row = rows.find((candidate) => candidate.id === rowId);
                if (!row) return previous;
                return previous[rowId] === row ? previous : { ...previous, [rowId]: row };
            });
            setPinnedRowNumbers((previous) => {
                if (pinned) {
                    const next = number ?? previous[rowId];
                    if (next === undefined) return previous;
                    return previous[rowId] === next ? previous : { ...previous, [rowId]: next };
                }
                if (previous[rowId] === undefined) return previous;
                const next = { ...previous };
                delete next[rowId];
                return next;
            });
        },
        [rows],
    );

    /**
     * Right-click on a row number or anywhere on a pinned-row copy.
     *
     * The row's real place in the source is untouched: the copy in the pinned
     * strip is the only thing that appears or disappears. Returns `true` when
     * the event belonged to a row so the header menu does not also open.
     */
    const openRowMenu = useCallback(
        (event: ReactMouseEvent<HTMLDivElement>): boolean => {
            const path = event.nativeEvent.composedPath?.() ?? [];
            const cell = path.find(
                (node): node is HTMLElement =>
                    node instanceof HTMLElement &&
                    node.classList.contains("rgCell") &&
                    node.hasAttribute("data-row-id"),
            );
            if (!cell) return false;
            const rowId = cell.getAttribute("data-row-id");
            if (!rowId || rowId === SUMMARY_ROW_ID) return false;
            const isCopy = cell.getAttribute("data-pinned-copy") === "true";
            // The row header's `data-rgrow` is the RENDERED index (sorting
            // included), which is exactly the number the copy must show.
            const renderedIndex = Number(cell.getAttribute("data-rgrow"));
            event.preventDefault();
            event.stopPropagation();
            const pinned = isCopy || pinnedRowIdSet.has(rowId);
            const items: GridMenuItem[] = [
                pinned
                    ? {
                          id: "unpin-row",
                          label: "Открепить",
                          icon: "unpin" as const,
                          onSelect: () => setRowPinned(rowId, false),
                      }
                    : {
                          id: "pin-row",
                          label: "Закрепить",
                          icon: "pin" as const,
                          onSelect: () =>
                              setRowPinned(
                                  rowId,
                                  true,
                                  Number.isFinite(renderedIndex) ? renderedIndex + 1 : undefined,
                              ),
                      },
            ];
            setGridMenuOpen(true);
            setGridMenu({ x: event.clientX, y: event.clientY, items });
            return true;
        },
        [pinnedRowIdSet, setRowPinned],
    );

    /** The grid shell's right-click: a row menu wins, then a header menu. */
    const openGridContextMenu = useCallback(
        (event: ReactMouseEvent<HTMLDivElement>) => {
            if (openRowMenu(event)) return;
            openHeaderMenu(event);
        },
        [openHeaderMenu, openRowMenu],
    );

    const handleUnhide = useCallback(
        (button: (typeof unhideButtons)[number]) => {
            if (button.service) {
                onServiceColumnsChange?.(true);
                return;
            }
            clearGridSelection();
            show(button.props);
        },
        [clearGridSelection, onServiceColumnsChange, show],
    );

    // First placement, and again whenever the columns change (the header is laid
    // out asynchronously, so a single early frame is not enough).
    useEffect(() => {
        if (!filteringEnabled) return;
        const epoch = createGridEpoch();
        const token = epoch.next();
        let attempts = 0;
        let lastCount = -1;
        const tick = () => {
            if (!epoch.isCurrent(token)) return;
            measureFunnels();
            const grid = gridRef.current;
            const count = grid ? grid.querySelectorAll(".rgHeaderCell [data-prop]").length : 0;
            attempts += 1;
            const settled = count === lastCount && count > 0;
            lastCount = count;
            if (!settled && attempts < 40) window.setTimeout(tick, 100);
        };
        tick();
        return () => {
            epoch.next();
        };
    }, [columns, filteringEnabled, measureFunnels]);

    // The column whose header CELL is under the pointer. The overlay mirrors it
    // onto its funnel: a collapsed button is zero-width, so it can never receive
    // the hover that would open it.
    const [hoveredHeaderProp, setHoveredHeaderProp] = useState<string | null>(null);
    // The columns whose funnel is VISIBLE right now (hovered, or pinned by an
    // applied filter). Written onto each matching label as
    // `data-funnel-open="true"`: the button lives in the overlay, so a header
    // label cannot see it, and CSS cannot correlate the two otherwise.
    useEffect(() => {
        const grid = gridRef.current;
        if (!grid) return;
        const open = new Set(Object.keys(columnFilters ?? {}));
        if (hoveredHeaderProp !== null) open.add(hoveredHeaderProp);
        for (const label of grid.querySelectorAll<HTMLElement>(".report-header__title")) {
            const prop = label.getAttribute("data-prop");
            // The label's own marker: the funnel is an overlay sibling, so this
            // is the only thing CSS can read from the header side.
            if (prop !== null && open.has(prop)) label.setAttribute("data-funnel-open", "true");
            else label.removeAttribute("data-funnel-open");
        }
    }, [columnFilters, hoveredHeaderProp, funnels]);
    useEffect(() => {
        const grid = gridRef.current;
        if (!grid || !filteringEnabled) return;
        const onPointerMove = (event: MouseEvent) => {
            const target = event.target as Element | null;
            // The column boundary is RevoGrid's resize handle: the funnel must
            // not open there. Even offset 7px away it sits next to the strip
            // the pointer is aiming for, and a moving control beside a 6px
            // target is exactly what made resizing feel impossible.
            if (target?.closest?.(".resizable")) {
                setHoveredHeaderProp(null);
                return;
            }
            // Moving onto OUR overlay button must not close it: the button is
            // the thing the user is aiming at, so its own column stays hovered.
            const funnel = target?.closest?.(".report-header-funnels [data-prop]");
            if (funnel) {
                setHoveredHeaderProp(funnel.getAttribute("data-prop"));
                return;
            }
            const cell = target?.closest?.(".rgHeaderCell");
            const prop = cell?.querySelector?.("[data-prop]")?.getAttribute("data-prop") ?? null;
            setHoveredHeaderProp((previous) => (previous === prop ? previous : prop));
        };

        // On the DOCUMENT, not the grid: the funnel layer is a SIBLING of
        // `revo-grid` (it has to be — it must sit in the shell's stacking
        // context, above the header), so a listener on the grid never sees the
        // pointer entering the button. That is why the funnel closed exactly as
        // the pointer reached it.
        //
        // BOTH events: a real mouse fires `pointermove`, while synthetic input
        // delivers `mousemove`. The handler reads only `target`. Do not add a
        // document-level `pointerleave` here: it fires while the pointer crosses
        // from a header cell to the overlay sibling, clearing the marker in the
        // small gap before the next pointermove reopens it (visible as a rapid
        // reveal/hide animation at the cell edge).
        document.addEventListener("pointermove", onPointerMove, true);
        document.addEventListener("mousemove", onPointerMove, true);
        return () => {
            document.removeEventListener("pointermove", onPointerMove, true);
            document.removeEventListener("mousemove", onPointerMove, true);
        };
    }, [filteringEnabled]);

    useEffect(() => {
        const grid = gridRef.current;
        if (!grid) return;
        for (const label of grid.querySelectorAll<HTMLElement>(".report-header__title")) {
            if (label.getAttribute("data-prop") === hoveredHeaderProp) {
                label.setAttribute("data-hovered", "true");
            } else {
                label.removeAttribute("data-hovered");
            }
        }
    }, [hoveredHeaderProp]);

    const measureViewport = useCallback(async () => {
        const grid = gridRef.current;
        if (!grid || !onViewStatsChange) return;
        const [columns, visibleSource] = await Promise.all([
            gridAdapter.getColumns(),
            gridAdapter.getVisibleRows(rows),
        ]);
        const visible = (visibleSource as GridRow[]).filter(
            (row) => !row.isPlaceholder && !row.isDeleted,
        );
        const counted = descriptors.reduce(
            (acc, descriptor) => {
                if (descriptor.kind === "calculated") acc.calculated += 1;
                else if (descriptor.fixed) acc.immutable += 1;
                else acc.editable += 1;
                return acc;
            },
            { immutable: 0, calculated: 0, editable: 0 },
        );
        const next: GridViewStats = {
            totalRows: rows.filter((row) => !row.isPlaceholder && !row.isDeleted).length,
            filteredRows: visible.length,
            totalCols: columns.length,
            filtersApplied: filtersAppliedRef.current,
            filteredColumns: filteredColumnPaths(),
            sortedColumns: sortedColumnPaths(),
            immutableCols: counted.immutable,
            calculatedCols: counted.calculated,
            editableCols: counted.editable,
            hiddenColumns: hiddenColumnEntries,
        };
        const previous = lastStatsRef.current;
        if (
            previous !== null &&
            previous.totalRows === next.totalRows &&
            previous.filteredRows === next.filteredRows &&
            previous.totalCols === next.totalCols &&
            previous.filtersApplied === next.filtersApplied &&
            previous.filteredColumns.length === next.filteredColumns.length &&
            previous.filteredColumns.every(
                (path, index) => path.join("→") === next.filteredColumns[index]?.join("→"),
            ) &&
            previous.sortedColumns.length === next.sortedColumns.length &&
            previous.sortedColumns.every(
                (entry, index) =>
                    entry.order === next.sortedColumns[index]?.order &&
                    entry.path.join("→") === next.sortedColumns[index]?.path.join("→"),
            ) &&
            previous.immutableCols === next.immutableCols &&
            previous.calculatedCols === next.calculatedCols &&
            previous.editableCols === next.editableCols &&
            (previous.hiddenColumns?.length ?? 0) === (next.hiddenColumns?.length ?? 0) &&
            (previous.hiddenColumns ?? []).every(
                (entry, index) =>
                    entry.number === next.hiddenColumns?.[index]?.number &&
                    entry.path.join("→") === next.hiddenColumns?.[index]?.path.join("→"),
            )
        ) {
            return;
        }
        lastStatsRef.current = next;
        onViewStatsChange(next);
    }, [
        descriptors,
        filteredColumnPaths,
        gridAdapter,
        hiddenColumnEntries,
        onViewStatsChange,
        rows,
        sortedColumnPaths,
    ]);

    /**
     * Drop this section's sorting: the grids' plugin, our state, the stored order,
     * the arrow class and the merges that a sorting suppresses. One place, because
     * the third click on a header, a reset through the menu and an empty
     * `aftersortingapply` must all leave exactly the same state behind.
     */
    /**
     * Drop THIS column's sorting — the third state of a header click.
     *
     * The plugin MERGES every config it receives into what it already holds
     * (`applySortingConfig` builds on its current state), so a prop assignment
     * can only ADD a column: the removal has to go through its own
     * `clearColumnSorting`, which is not exposed on the element. What IS exposed
     * is `clearSorting()` — so the whole sorting is cleared and immediately
     * re-applied from our state, which is the only place the answer lives.
     */
    const clearColumnSorting = useCallback(
        (prop: string) => {
            const columns = (sortingBySectionRef.current.get(section)?.columns ?? []).filter(
                (column) => column.prop !== prop,
            );
            if (columns.length === 0) sortingBySectionRef.current.delete(section);
            else sortingBySectionRef.current.set(section, { columns });
            writeStoredSorting(
                sortingScope,
                section,
                columns.map((column) => ({ prop: column.prop, order: column.order })),
            );
            if (columns.length === 0) {
                userSortedSectionsRef.current.delete(section);
                gridRef.current?.classList.remove("data-grid--user-sorted");
                const configured = configuredCellMergeRef.current;
                if (configured !== undefined && gridRef.current) {
                    gridRef.current.cellMerge = filtersActive ? [] : configured;
                }
                onSortingChange?.(false);
            }
            bumpSorting();
            const grid = gridRef.current;
            if (!grid) return;
            void (async () => {
                // Clear first: the plugin has no «drop one column» entry point.
                await grid.clearSorting();
                // Even with nothing left, the empty state is re-asserted: the
                // plugin's own bookkeeping must agree with the arrow, or the next
                // click starts its cycle from the wrong point (the dead presses).
                pushSortingToPlugin(columns);
            })();
        },
        [bumpSorting, filtersActive, onSortingChange, pushSortingToPlugin, section, sortingScope],
    );

    /** Drop this section's whole sorting (the «reset view» menu). */
    const resetSorting = useCallback(() => {
        const grid = gridRef.current;
        writeStoredSorting(sortingScope, section, []);
        const configured = configuredCellMergeRef.current;
        if (defaultSortColumns.length > 0) {
            // The form's first level is not a user choice: a reset returns to it
            // instead of leaving the tree dictionaries unsorted until reload.
            sortingBySectionRef.current.set(section, { columns: defaultSortColumns });
            userSortedSectionsRef.current.add(section);
            grid?.classList.add("data-grid--user-sorted");
            if (configured !== undefined && grid) grid.cellMerge = [];
            if (grid) pushSortingToPlugin(defaultSortColumns);
            onSortingChange?.(true);
        } else {
            sortingBySectionRef.current.delete(section);
            userSortedSectionsRef.current.delete(section);
            grid?.classList.remove("data-grid--user-sorted");
            if (configured !== undefined && grid) {
                grid.cellMerge = filtersActive ? [] : configured;
            }
            if (grid) pushSortingToPlugin([]);
            onSortingChange?.(false);
        }
        bumpSorting();
    }, [
        bumpSorting,
        defaultSortColumns,
        filtersActive,
        onSortingChange,
        section,
        sortingScope,
        pushSortingToPlugin,
    ]);

    const resetGridView = useCallback(async () => {
        const grid = gridRef.current;
        if (!grid) return;
        const plugins = await grid.getPlugins();
        const filterPlugin = plugins.find((plugin) => "clearFiltering" in plugin) as
            | { clearFiltering: () => Promise<void> }
            | undefined;
        await filterPlugin?.clearFiltering();
        // The same reset the third header click performs, so the menu and the
        // click leave an identical view — including the stored entry, which used
        // to survive here and come back on the next reload.
        if (sortMeasureTimer.current) window.clearTimeout(sortMeasureTimer.current);
        resetSorting();
        void measureViewport();
    }, [measureViewport, resetSorting]);

    const resetColumnWidths = useCallback(() => {
        resizedWidthsRef.current.clear();
        clearColumnWidths(sortingScope, widthKeySection);
        setWidthsVersion((version) => version + 1);
    }, [sortingScope, widthKeySection]);

    const { copySelection, cutSelection, pasteIntoSelection } = useGridClipboard({
        gridRef,
        gridAdapter,
        columns,
        flatColumns,
        rows,
        selectedRowIds,
        descriptorByKey,
        editableKeys,
        selectionRangeRef,
        selectionInPinnedRowRef,
        getVisibleRows,
        applyGridRange,
        updateSelectionRange,
        onPasteTruncated,
    });

    useGridGlobalEvents({
        gridRef,
        gridAdapter,
        copySelection,
        pasteIntoSelection,
        updateSelectionRange,
        selectionRangeRef,
        globalRange,
        setSelectedRowIds,
        rowSelectionAnchorRef,
        measureViewport,
        filteringEnabled,
        flatColumnsRef,
        descriptorByKey,
        setFilterTarget,
        activeLeaseRef,
        onReleaseLease,
        clearGridSelection,
    });
    /**
     * A create re-sorts the source, so the placeholder's screen y becomes some
     * other row (or the fresh placeholder). Hold the target by ID until the
     * reloaded rows arrive, then resolve it through the VISIBLE source — the
     * `rows` prop is raw and unsorted (front/AGENTS.md, landmine 2).
     */
    const pendingCreatedFocusRef = useRef<{ rowId: string; columnKey: string } | null>(null);
    const resolvingCreatedFocusRef = useRef(false);
    const resolveCreatedFocus = useCallback(async () => {
        const target = pendingCreatedFocusRef.current;
        if (!target || resolvingCreatedFocusRef.current) return;
        resolvingCreatedFocusRef.current = true;
        try {
            // RevoGrid applies the new source in its own render pass; a plain
            // rows change is not enough for getVisibleSource to be current.
            for (let attempt = 0; attempt < 40; attempt += 1) {
                const visible = await getVisibleRows();
                const cell = findCreatedFocusCell(
                    visible,
                    target.rowId,
                    flatColumns,
                    target.columnKey,
                );
                if (cell) {
                    const { x, y } = cell;
                    // Clear first: a column rebuild caches the live focus in
                    // `pendingColumnFocusRestore` and would repaint the old cell.
                    await gridAdapter.clearRange();
                    updateSelectionRange(null);
                    await applyGridRange({ x, y }, { x, y });
                    updateSelectionRange({ x, y, x1: x, y1: y });
                    void gridAdapter.scrollToCell(y, x).catch(() => undefined);
                    pendingCreatedFocusRef.current = null;
                    return;
                }
                await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
            }
            // Keep the target pending: a slow reload must not turn into a range
            // on the placeholder's old screen index.
        } finally {
            resolvingCreatedFocusRef.current = false;
        }
    }, [applyGridRange, flatColumns, getVisibleRows, gridAdapter, updateSelectionRange]);
    const focusCreatedRow = useCallback(
        (rowId: string, columnKey: string) => {
            pendingCreatedFocusRef.current = { rowId, columnKey };
            void resolveCreatedFocus();
        },
        [resolveCreatedFocus],
    );
    useEffect(() => {
        if (pendingCreatedFocusRef.current) void resolveCreatedFocus();
    }, [resolveCreatedFocus, rows]);

    // The handle reads the CURRENT callbacks through a ref instead of being
    // rebuilt: React detaches and re-attaches a handle whose identity changed, and
    // on a Stencil host that re-attachment rewrites the element's props, which
    // schedules one more render — a closed loop.
    const handleRef = useRef({
        getExportState,
        copySelection,
        pasteIntoSelection,
        clearSelection: clearGridSelection,
        resetColumnWidths,
        resetFiltersSorting: resetGridView,
        focusCreatedRow,
    });
    handleRef.current = {
        getExportState,
        copySelection,
        pasteIntoSelection,
        clearSelection: clearGridSelection,
        resetColumnWidths,
        resetFiltersSorting: resetGridView,
        focusCreatedRow,
    };
    clipboardRef.current = { copy: copySelection, paste: pasteIntoSelection };

    useImperativeHandle(
        forwardedRef,
        () => ({
            getExportState: (...args) => handleRef.current.getExportState(...args),
            copySelection: (...args) => handleRef.current.copySelection(...args),
            pasteIntoSelection: (...args) => handleRef.current.pasteIntoSelection(...args),
            clearSelection: (...args) => handleRef.current.clearSelection(...args),
            resetColumnWidths: (...args) => handleRef.current.resetColumnWidths(...args),
            resetFiltersSorting: (...args) => handleRef.current.resetFiltersSorting(...args),
            focusCreatedRow: (...args) => handleRef.current.focusCreatedRow(...args),
        }),
        [],
    );

    useGridKeyboard({
        gridRef,
        gridAdapter,
        selectionRangeRef,
        selectedRowIds,
        clearGridSelection,
        setSelectedRowIds,
        rowSelectionAnchorRef,
        copySelection,
        cutSelection,
        selectAllCells,
        section,
    });

    const rowsRef = useRef(rows);
    rowsRef.current = rows;

    const openHandoffEditor = useCallback(
        (cell: { x: number; y: number }) => {
            const grid = gridRef.current;
            const column = flatColumnsRef.current[cell.x];
            const prop = column?.prop === undefined ? undefined : String(column.prop);
            if (!grid || !prop || readOnly || selectionInPinnedRowRef.current) return;
            const row = rowsRef.current[cell.y];
            if (!row) return;
            const descriptor = descriptorByKey.get(prop);
            if (
                !descriptor ||
                !editableKeys.has(descriptor.key) ||
                !canEditDescriptor(descriptor, row)
            )
                return;
            // The source editor is torn down by replaying RevoGrid's own Escape
            // path in the navigation hook. That teardown only schedules a
            // Stencil render; the native revogr-edit stays mounted until the
            // next animation frame. Opening a new edit while it is still live
            // renders a built-in text input on the target cell instead of the
            // custom SmartSelect. Wait for the old editor to unmount, then open
            // the target with the handoff mark so its search field opens
            // focused and empty — no stale seed from the text cell we came from.
            const view = grid.ownerDocument?.defaultView;
            const openEditor = (attempt: number) => {
                // Bound the wait so a teardown that never happens cannot hang
                // the handoff; past the cap, open anyway.
                if (
                    grid.querySelector("revogr-edit") &&
                    attempt < 5 &&
                    view?.requestAnimationFrame
                ) {
                    view.requestAnimationFrame(() => openEditor(attempt + 1));
                    return;
                }
                markEditorHandoff({ prop, row: cell.y });
                void grid.setCellEdit(cell.y, prop);
            };
            if (view?.requestAnimationFrame) {
                view.requestAnimationFrame(() => openEditor(0));
            } else {
                openEditor(5);
            }
        },
        [
            gridRef,
            readOnly,
            selectionInPinnedRowRef,
            descriptorByKey,
            editableKeys,
            canEditDescriptor,
        ],
    );

    const isCalculatedCell = useCallback(
        ({ x }: { x: number; y: number }) => {
            const prop = flatColumns[x]?.prop;
            if (prop === undefined || prop === null) return false;
            const descriptor = descriptorByKey.get(String(prop));
            return descriptor?.kind === "calculated" || descriptor?.calculatedText === true;
        },
        [descriptorByKey, flatColumns],
    );

    useGridEnterNavigation({
        gridRef,
        gridAdapter,
        selectionRangeRef,
        applyGridRange,
        updateSelectionRange,
        getVisibleRows,
        globalRange,
        columnCount: flatColumns.length,
        openTargetEditor: openHandoffEditor,
        isCalculatedCell,
        shouldMoveRight: (row, rowIndex) => {
            if (fillDirection === "horizontal") return true;
            return row?.isPlaceholder === true || rowIndex >= rows.length - 1;
        },
        // Mouse picks have no Enter keydown to mark. RevoGrid reads
        // `preventFocus` synchronously, so decide from the latest render.
        shouldMoveRightForPick: (rowIndex) => {
            const current = rowsRef.current;
            return (
                fillDirection === "horizontal" ||
                current[rowIndex]?.isPlaceholder === true ||
                rowIndex >= current.length - 1
            );
        },
    });

    useEffect(() => {
        const frame = requestAnimationFrame(() => {
            void refreshHorizontalScrollbar();
            void measureViewport();
            scheduleFunnelMeasure();
        });
        const observer = new ResizeObserver(() => {
            void refreshHorizontalScrollbar();
            void measureViewport();
            scheduleUnhideMeasure();
            scheduleFunnelMeasure();
        });
        if (gridRef.current) observer.observe(gridRef.current);
        return () => {
            cancelAnimationFrame(frame);
            observer.disconnect();
        };
    }, [
        columns,
        headerPinned,
        measureViewport,
        refreshHorizontalScrollbar,
        rowHeight,
        rows,
        scheduleFunnelMeasure,
        scheduleUnhideMeasure,
    ]);

    // Wheel over the horizontal scrollbar strip scrolls it horizontally
    // (native Chrome behavior scrolls the vertical axis instead). The strips
    // are real DOM elements: revo-grid's virtual horizontal scrollbar in
    // pinned mode and our external one in unpinned mode. Native listener —
    // React's onWheel is passive and can't preventDefault.
    useEffect(() => {
        const shell = shellRef.current;
        if (!shell) return;
        const handleWheel = (event: WheelEvent) => {
            if (event.deltaY === 0 && event.deltaX === 0) return;
            const target = event.target as Node | null;
            if (!target) return;
            const internal = gridRef.current?.querySelector("revogr-scroll-virtual.horizontal");
            const external = horizontalScrollRef.current;
            const strip =
                (internal?.contains(target) ? internal : null) ??
                (external?.contains(target) ? external : null);
            if (!strip) return;
            // No horizontal overflow — let the wheel fall through so the
            // vertical axis keeps working.
            if (strip.scrollWidth <= strip.clientWidth) return;
            event.preventDefault();
            strip.scrollLeft += event.deltaY + event.deltaX;
        };
        shell.addEventListener("wheel", handleWheel, { passive: false });
        return () => shell.removeEventListener("wheel", handleWheel);
    }, []);

    return (
        <div
            ref={shellRef}
            className={[
                "revo-grid-shell",
                headerPinned && "revo-grid-shell--pinned",
                !headerPinned && !hasHorizontalOverflow && "revo-grid-shell--no-hscroll",
            ]
                .filter(Boolean)
                .join(" ")}
            style={
                {
                    "--grid-content-height": `${contentHeight}px`,
                    "--grid-header-height": `${headerHeight}px`,
                    "--grid-header-row-height": `${rowHeight}px`,
                    "--rm-summary-row-height": `${rowHeight}px`,
                } as CSSProperties
            }
            onPointerMove={(event) => {
                // Two kinds of cell hints share one floating HeroUI Tooltip:
                // a cell leased by another participant (`data-remote-lock`) and
                // a cell locked by another value of the row (`data-cell-hint`).
                const element = event.target as Element;
                const target =
                    element.closest?.("[data-remote-lock]") ??
                    element.closest?.("[data-cell-hint]") ??
                    null;
                if (target === remoteTooltipTargetRef.current) return;
                remoteTooltipTargetRef.current = target;
                if (!target) {
                    setRemoteTooltip(null);
                    return;
                }
                const rect = target.getBoundingClientRect();
                setRemoteTooltip({
                    text:
                        target.getAttribute("data-remote-lock") ??
                        target.getAttribute("data-cell-hint") ??
                        "Ячейка занята другим пользователем",
                    left: rect.left + rect.width / 2,
                    top: rect.top,
                });
            }}
            onPointerLeave={() => {
                remoteTooltipTargetRef.current = null;
                setRemoteTooltip(null);
            }}
            onContextMenu={openGridContextMenu}
        >
            <Tooltip isOpen={remoteTooltip !== null}>
                <Tooltip.Trigger
                    className="remote-cell-tooltip-trigger"
                    // Positioning anchor for a programmatic tooltip, not a
                    // command: keep it out of the a11y tree and tab order.
                    role="presentation"
                    tabIndex={-1}
                    style={{
                        left: remoteTooltip?.left ?? -1000,
                        top: remoteTooltip?.top ?? -1000,
                    }}
                >
                    <span aria-hidden="true" />
                </Tooltip.Trigger>
                <Tooltip.Content placement="top" className="grid-cell-tooltip">
                    {remoteTooltip?.text}
                </Tooltip.Content>
            </Tooltip>
            {/* The funnels: OUR buttons, positioned over the header cells. See
                `measureFunnels` for why they cannot live in the header template. */}
            <div ref={funnelLayerRef} className="report-header-funnels">
                {funnels.map((funnel) => (
                    <button
                        key={funnel.prop}
                        type="button"
                        className={
                            columnFilters?.[funnel.prop] !== undefined
                                ? "header-filter-button is-active"
                                : "header-filter-button"
                        }
                        aria-label={`Фильтр: ${funnel.label}`}
                        aria-pressed={columnFilters?.[funnel.prop] !== undefined}
                        data-filter-order={
                            columnFilters?.[funnel.prop]
                                ? Object.keys(columnFilters).indexOf(funnel.prop) + 1
                                : undefined
                        }
                        data-prop={funnel.prop}
                        data-cell-hover={hoveredHeaderProp === funnel.prop ? "true" : undefined}
                        style={{
                            left: funnel.left,
                            top: funnel.top,
                            height: funnel.height,
                        }}
                        onClick={(event) => {
                            event.preventDefault();
                            event.stopPropagation();
                            const cell = gridRef.current
                                ?.querySelector(`.rgHeaderCell [data-prop="${funnel.prop}"]`)
                                ?.closest(".rgHeaderCell");
                            // Measure BEFORE awaiting the visible rows: the click's
                            // currentTarget is gone once the event handler returns.
                            const anchor = (cell ?? event.currentTarget).getBoundingClientRect();
                            void selectedCellSeed().then((seed) =>
                                setFilterTarget({
                                    column: funnel.prop,
                                    label: funnel.label,
                                    anchor,
                                    seed,
                                }),
                            );
                        }}
                    >
                        <span className="header-filter-button__icon" aria-hidden="true" />
                        {columnFilters?.[funnel.prop] ? (
                            <span className="header-filter-button__order">
                                {Object.keys(columnFilters).indexOf(funnel.prop) + 1}
                            </span>
                        ) : null}
                    </button>
                ))}
            </div>
            <div ref={unhideLayerRef} className="report-header-unhide">
                {unhideButtons.map((button) => (
                    <GridUnhideButton
                        key={button.key}
                        label={button.label}
                        entries={button.entries}
                        style={{ left: button.left, top: button.top }}
                        priority={button.priority}
                        onPress={() => handleUnhide(button)}
                    />
                ))}
            </div>
            <div ref={verticalScrollRef} className="revo-grid-vertical-scroller">
                <RevoGrid
                    ref={gridRef}
                    className={[
                        "data-grid",
                        headerRowCount > 1 && "data-grid--merged-header",
                        headerRowCount > 2 && "data-grid--three-level-header",
                        Boolean(pinnedTopSource?.length) && "data-grid--summary",
                        pinnedCopyRows.length > 0 && "data-grid--pinned-rows",
                        userSortedSectionsRef.current.has(section) && "data-grid--user-sorted",
                    ]
                        .filter(Boolean)
                        .join(" ")}
                    columns={columns}
                    source={visibleRows}
                    pinnedTopSource={gridPinnedTopSource}
                    plugins={plugins ?? EMPTY_PLUGIN_LIST}
                    // A typed value is saved when focus leaves the cell, not
                    // only on Enter/Tab (the vendor text editor saves on close).
                    applyOnClose
                    {...(treeConfig ? { tree: treeConfig } : {})}
                    theme="compact"
                    range
                    useClipboard={false}
                    resize
                    rowHeaders={rowHeaders}
                    editors={editors}
                    readonly={readOnly}
                    rowSize={rowHeight}
                    colSize={150}
                    accessible
                    onAftersourceset={() => {
                        void refreshHorizontalScrollbar();
                        void measureViewport();
                        scheduleFunnelMeasure();
                        void syncPinnedRowNumbers();
                    }}
                    onHeaderclick={(event) => {
                        // Ctrl+click ADDS a sort level; a plain click REPLACES the
                        // whole sorting. The modifier must come from the click's own
                        // mouse event (`headerclick` carries it) — `beforesorting`
                        // reports `additive` taken from `originalEvent.shiftKey`,
                        // always false for a Ctrl+click, and does not carry the
                        // event at all. The value is consumed by the matching
                        // `beforesorting` below and reset right after.
                        const originalEvent = (
                            event.detail as { originalEvent?: MouseEvent } | undefined
                        )?.originalEvent;
                        additiveSortRef.current =
                            originalEvent?.ctrlKey === true || originalEvent?.metaKey === true;
                    }}
                    onBeforesorting={(event) => {
                        // The click's outcome is OURS, not the plugin's.
                        //
                        // `headerclick` derives the next order from its own
                        // `this.sorting`, which it learns only through
                        // `aftercolumnsset` — and that event is not emitted on every
                        // path (a filter re-applying the source, a chunk arriving).
                        // When it misses, the plugin starts from `undefined`, which it
                        // reads as «reset»: the click switched the sorting OFF instead
                        // of moving it — the dead presses and jumps in the reports.
                        //
                        // `sortingBySectionRef` always has the answer, so every click
                        // is resolved from there: asc → desc → off. The plugin's own
                        // guess is never used for a column we know.
                        const detail = event.detail as {
                            column?: { prop?: string };
                            order?: "asc" | "desc";
                        };
                        const prop = detail?.column?.prop;
                        if (prop !== undefined) {
                            const columns = sortingBySectionRef.current.get(section)?.columns ?? [];
                            const stored = columns.find(
                                (column) => column.prop === String(prop),
                            )?.order;

                            if (stored === "desc") {
                                // The third state. `beforesorting` only arrives after
                                // `getNextOrder()` already reset the plugin, and
                                // cancelling the event would leave the plugin's
                                // bookkeeping untouched — so the reset is applied here,
                                // in one place, for every way into it.
                                event.preventDefault();
                                clearColumnSorting(String(prop));
                                return;
                            }

                            const next: GridSortingOrder = stored === "asc" ? "desc" : "asc";
                            detail.order = next;
                            // A plain click REPLACES the sorting — «отсортировать по
                            // этому столбцу». Multi-column sorting is an explicit
                            // Ctrl+click, as every table does it; keeping the other
                            // columns on a plain click turned a second click into a
                            // second sort level (the numbered arrows), which nobody
                            // asked for.
                            //
                            // The modifier is read from the ORIGINAL mouse event: the
                            // plugin neither passes it through nor learns it from the
                            // header click, so `detail.additive` never arrives.
                            const additive = additiveSortRef.current;
                            // One click, one value: the next click sets its own.
                            queueMicrotask(() => {
                                additiveSortRef.current = false;
                            });
                            const remaining = additive
                                ? columns.filter((column) => column.prop !== String(prop))
                                : [];
                            const applied = [
                                ...remaining,
                                {
                                    prop: String(prop),
                                    order: next,
                                    cellCompare: sortCellCompare,
                                },
                            ];
                            sortingBySectionRef.current.set(section, { columns: applied });
                            // The plugin is told the SAME state: its column list
                            // order is the sort priority (`sortingOrder`), so the
                            // list must be handed over explicitly — see
                            // `pushSortingToPlugin`.
                            pushSortingToPlugin(applied);
                            writeStoredSorting(
                                sortingScope,
                                section,
                                applied.map((column) => ({
                                    prop: column.prop,
                                    order: column.order,
                                })),
                            );
                            userSortedSectionsRef.current.add(section);
                            gridRef.current?.classList.add("data-grid--user-sorted");
                            onSortingChange?.(true);
                            bumpSorting();
                        }
                        // Remove index-based merges before RevoGrid reorders
                        // rows. RevoGrid starts sorting in a debounced job after
                        // this event; queue the plugin update so it cannot reset
                        // the sort while the lifecycle event is still running.
                        queueMicrotask(() => {
                            if (!gridRef.current || configuredCellMergeRef.current === undefined)
                                return;
                            gridRef.current.cellMerge = [];
                        });
                        userSortedSectionsRef.current.add(section);
                        gridRef.current?.classList.add("data-grid--user-sorted");
                    }}
                    onAftersortingapply={(event) => {
                        // The PLUGIN applied a sorting — it does not say what the
                        // state SHOULD be. Every click is resolved in
                        // `onBeforesorting` before this event fires, so this
                        // handler only keeps the leaves in step with the plugin
                        // (they carry the `order`) and re-measures the header.
                        //
                        // Treating its payload as the truth is what produced the
                        // dead presses: after a reset the plugin can report an empty
                        // sorting while our state still holds one, and adopting
                        // that erased the state the next click reads.
                        const sorting = sortingConfigFromEvent(event.detail);
                        const ours = sortingBySectionRef.current.get(section)?.columns ?? [];
                        // The leaves carry the sorting `order`, so a CHANGED sorting
                        // has to rebuild the columns. An unchanged one must NOT: the
                        // rebuild re-emits the sorting events, and rebuilding on
                        // every emission is a closed loop — «Maximum update depth
                        // exceeded» on every grid that sorts (the dictionaries
                        // crashed the page).
                        const next = sorting.columns.map(
                            (column) => `${column.prop}:${column.order}`,
                        );
                        const current = ours.map((column) => `${column.prop}:${column.order}`);
                        const changed =
                            next.length !== current.length ||
                            next.some((entry, index) => entry !== current[index]);
                        // The plugin MERGES every config it receives and, for a
                        // Ctrl+click, first applies its OWN guess — a single column,
                        // because it learned `this.sorting` from a config it never
                        // saw. Our list is the truth, so it is re-asserted whenever
                        // the plugin ends up disagreeing with it.
                        if (changed) {
                            pushSortingToPlugin(ours);
                            bumpSorting();
                        }
                        // The event fires in BURSTS for one click (the grid
                        // re-emits while it applies), and each one lands before
                        // the new header layout exists. Re-measuring the funnels
                        // on every burst made the header twitch mid-click and
                        // swallowed the next click. One pass, on the frame AFTER
                        // the burst, is what a click actually changes.
                        window.clearTimeout(sortMeasureTimer.current);
                        sortMeasureTimer.current = window.setTimeout(() => {
                            scheduleFunnelMeasure();
                            void measureViewport();
                        }, 250);
                    }}
                    onBeforefilterapply={(event) => {
                        // Filtering trims the data source synchronously, and there
                        // row count on the next tick. The event carries the new
                        // filter collection (empty when filters were cleared).
                        const collection = (
                            event as CustomEvent<{ collection?: Record<string, unknown> }>
                        ).detail?.collection;
                        filtersAppliedRef.current =
                            !!collection && Object.keys(collection).length > 0;
                        // Merges are INDEX-based: they were computed for the rows
                        // that were visible before the filter. Once the source is
                        // trimmed, a merge can span two unrelated records — the
                        // same hazard sorting already guards against (see
                        // `onBeforesorting`). Dropped on the same microtask, so
                        // the plugin update cannot fight the lifecycle event.
                        queueMicrotask(() => {
                            if (!gridRef.current || configuredCellMergeRef.current === undefined)
                                return;
                            const sorted =
                                (sortingBySectionRef.current.get(section)?.columns.length ?? 0) > 0;
                            gridRef.current.cellMerge =
                                sorted || filtersAppliedRef.current || hiddenActiveRef.current
                                    ? []
                                    : configuredCellMergeRef.current;
                        });
                        setTimeout(() => void measureViewport(), 0);
                    }}
                    onContentsizechanged={() => {
                        void refreshHorizontalScrollbar();
                        scheduleFunnelMeasure();
                        scheduleUnhideMeasure();
                    }}
                    onViewportscroll={(event) => {
                        if (event.detail.dimension === "rgCol") {
                            if (!headerPinned) {
                                const scrollbar = horizontalScrollRef.current;
                                if (scrollbar && scrollbar.scrollLeft !== event.detail.coordinate) {
                                    scrollbar.scrollLeft = event.detail.coordinate;
                                }
                            }
                        } else {
                            scheduleScrollRemember();
                        }
                        void measureViewport();
                        scheduleFunnelMeasure();
                        scheduleUnhideMeasure();
                    }}
                    onAftercolumnresize={(event) => {
                        const changed: Array<{ prop: string; width: number }> = [];
                        for (const column of Object.values(event.detail)) {
                            if (column?.prop !== undefined && typeof column.size === "number") {
                                resizedWidthsRef.current.set(
                                    columnWidthKey(widthKeySection, String(column.prop)),
                                    column.size,
                                );
                                changed.push({ prop: String(column.prop), width: column.size });
                            }
                        }
                        if (changed.length > 0) {
                            console.log(
                                "[column-resize]",
                                JSON.stringify({ section: widthKeySection, columns: changed }),
                            );
                        }
                        void refreshHorizontalScrollbar();
                        void measureViewport();
                        scheduleFunnelMeasure();
                        scheduleUnhideMeasure();
                    }}
                    onBeforeeditstart={beforeEditStart}
                    onBeforeedit={beforeEdit}
                    onAfteredit={afterEdit}
                    onBeforerangeedit={beforeRangeEdit}
                    onBeforecellfocus={(event) => {
                        selectionInPinnedRowRef.current = event.detail.type === "rowPinStart";
                        updateSelectionRange({
                            x: event.detail.colIndex,
                            y: event.detail.rowIndex,
                            x1: event.detail.colIndex,
                            y1: event.detail.rowIndex,
                        });
                    }}
                    onBeforerange={(event) => {
                        selectionInPinnedRowRef.current = event.detail.type === "rowPinStart";
                        updateSelectionRange(event.detail.newRange);
                    }}
                />
            </div>
            <div
                ref={horizontalScrollRef}
                className="revo-grid-external-scrollbar"
                style={{
                    display: hasHorizontalOverflow ? undefined : "none",
                    // The bar stops before the vertical scrollbar's lane, so the
                    // two bars never overlap in the bottom-right corner (same as
                    // the renovation plan).
                    right: verticalScrollbarLane > 0 ? verticalScrollbarLane : undefined,
                }}
                role="group"
                aria-label="Горизонтальная прокрутка таблицы"
                tabIndex={0}
                onScroll={(event) => {
                    void gridRef.current?.scrollToCoordinate({
                        x: event.currentTarget.scrollLeft,
                    });
                }}
            >
                <div style={{ width: horizontalContentWidth }} />
            </div>
            {goToTarget ? (
                <RowGoToFilter
                    anchor={goToTarget}
                    total={Math.max(1, visibleRowCountRef.current)}
                    maxColumn={flatColumns.length}
                    storageScope={filterDraftScope}
                    onGoTo={(position) => void scrollToRowPosition(position)}
                    onGoToColumn={(number) => void gridRef.current?.scrollToColumnIndex(number - 1)}
                    onClose={() => setGoToTarget(null)}
                />
            ) : null}
            {filterTarget ? (
                <ColumnFilterPopover
                    column={filterTarget.column}
                    columnLabel={filterTarget.label}
                    anchor={filterTarget.anchor}
                    facets={facetSourceFor(filterTarget.column)}
                    order={facetOrder(filterTarget.column)}
                    dateOnly={descriptorByKey.get(filterTarget.column)?.kind === "date"}
                    seed={filterTarget.seed}
                    initial={columnFilters?.[filterTarget.column] ?? null}
                    storageScope={filterDraftScope}
                    // «По умолчанию» is the same state «Сбросить все фильтры
                    // и сортировки» restores: no constraint on this column.
                    defaultFilter={null}
                    onApply={(filter) => applyColumnFilter(filterTarget.column, filter)}
                    onClose={() => setFilterTarget(null)}
                />
            ) : null}
            <GridContextMenu
                request={gridMenu}
                isOpen={gridMenuOpen}
                onOpenChange={setGridMenuOpen}
            />
        </div>
    );
}

export const DataGrid = forwardRef(DataGridInner);

function translateUpdates(
    section: SectionId,
    updates: CellUpdate[],
    assets: ReferenceOption[],
): CellUpdate[] {
    if (section === "rawMaterials" || section === "logisticsUsers") {
        return updates.map((update) =>
            update.field === "assetNames"
                ? { ...update, field: "assetIds", value: namesToIds(update.value, assets) }
                : update,
        );
    }
    return updates;
}

function translatePlaceholderPatch(
    section: SectionId,
    patch: Record<string, unknown>,
    assets: ReferenceOption[],
): Record<string, unknown> {
    if ((section === "rawMaterials" || section === "logisticsUsers") && "assetNames" in patch) {
        return {
            ...patch,
            assetIds: namesToIds(patch.assetNames as CellUpdate["value"], assets),
        };
    }
    return patch;
}

function namesToIds(value: CellUpdate["value"], assets: ReferenceOption[]): CellUpdate["value"] {
    const names = Array.isArray(value) ? value : [];
    const idsByName = new Map(
        assets.map(({ id, name }) => [name.trim().toLocaleLowerCase("ru-RU"), id]),
    );
    // An unmatched name is not a valid asset reference: passing the name string
    // through as an id would send garbage to the backend. Drop it instead — the
    // server would reject it anyway, and this keeps the payload honest.
    return names
        .map((name) => idsByName.get(name.toLocaleLowerCase("ru-RU")))
        .filter((id): id is string => typeof id === "string");
}

function columnWidthKey(section: string, prop: string): string {
    return `${section}\u0000${prop}`;
}

function persistColumnWidths(project: string, section: string, widths: Map<string, number>): void {
    const prefix = `${section}\u0000`;
    const bare = new Map<string, number>();
    for (const [key, width] of widths) {
        if (key.startsWith(prefix)) bare.set(key.slice(prefix.length), width);
    }
    saveColumnWidths(project, section, bare);
}

export function restoreColumnWidths(
    columns: Array<{ prop?: unknown; size?: number; children?: unknown[] }>,
    widths: Map<string, number>,
    section: string,
) {
    for (const column of columns) {
        if (column.prop !== undefined) {
            const width = widths.get(columnWidthKey(section, String(column.prop)));
            if (width !== undefined) column.size = width;
        }
        if (Array.isArray(column.children)) {
            restoreColumnWidths(
                column.children as Array<{ prop?: unknown; size?: number; children?: unknown[] }>,
                widths,
                section,
            );
        }
    }
}
