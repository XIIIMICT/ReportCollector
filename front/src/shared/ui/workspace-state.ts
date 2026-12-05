export type UndoState = {
    enabled: boolean;
    offline: boolean;
    canUndo: boolean;
    canRedo: boolean;
    onUndo: () => void;
    onRedo: () => void;
};

/** Neutral state of a workspace footer before the active tab publishes its own.
 * The no-op callbacks must be shared too: a fresh object on every mount would
 * make the footer appearance churn without a real state change. Tab switches
 * keep their explicit `if (tab.id === selectedTabId) return` guard — clearing
 * state on the active tab would discard state the mounted section just published. */
export const EMPTY_UNDO_STATE: UndoState = {
    enabled: false,
    offline: false,
    canUndo: false,
    canRedo: false,
    onUndo: () => {},
    onRedo: () => {},
};

export type ArchiveItem = {
    id: string;
    name: string;
    description?: string;
};

export type ArchiveState = {
    items: ArchiveItem[];
    selectedKey: string | null;
    onSelect: (snapshotId: string | null) => void;
};
