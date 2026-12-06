/** Undo/redo availability of the mounted tab, reported to the workspace footer. */
export type KppkUndoActions = {
    canUndo: boolean;
    canRedo: boolean;
    onUndo: () => void;
    onRedo: () => void;
};

/** Neutral state of the freshly mounted tab. Tab switches keep their explicit
 * active-tab guard: the mounted section publishes its real state right after
 * the switch, so clearing the active tab's state would discard that report. */
export const EMPTY_UNDO_ACTIONS: KppkUndoActions = {
    canUndo: false,
    canRedo: false,
    onUndo: () => {},
    onRedo: () => {},
};
