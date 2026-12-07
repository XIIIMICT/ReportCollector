/**
 * One-shot signal for an editor opened by the Enter rightward handoff.
 *
 * RevoGrid constructs the custom editor only after `setCellEdit()` reaches the
 * viewport, so the navigation hook cannot pass a prop to it. The hook marks the
 * handoff synchronously before `setCellEdit()`; the next React editor to mount
 * consumes the mark and opens SmartSelect with its search field visible and
 * focused, and with no seed from the previous cell's text.
 */
export type EditorHandoff = {
    /** Column prop of the cell the handoff opens. */
    prop: string;
    /** Row (rgRow) the handoff opens. */
    row: number;
};

type Pending = EditorHandoff & { token: number };

let pending: Pending | null = null;
let token = 0;

/** Mark the editor that the Enter handoff is about to open. */
export function markEditorHandoff(handoff: EditorHandoff): void {
    const next = { ...handoff, token: ++token };
    pending = next;
    // An editor that never opens must not hand its mark to a later edit.
    setTimeout(() => {
        if (pending?.token === next.token) pending = null;
    }, 1000);
}

/**
 * Consume the handoff mark if it belongs to this editor. A mismatch leaves the
 * mark intact: another editor may mount before the target one. Only a matching
 * editor clears it, and the timeout above drops a mark nobody consumes.
 */
export function consumeEditorHandoff(prop: string, row: number): boolean {
    const handoff = pending;
    if (!handoff || handoff.prop !== prop || handoff.row !== row) return false;
    pending = null;
    return true;
}
