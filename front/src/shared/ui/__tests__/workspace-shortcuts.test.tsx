import { afterEach, expect, test } from "bun:test";

import { cleanup, fireEvent, render } from "@testing-library/react";

import { useUndoRedoShortcuts } from "../workspace-shortcuts";

afterEach(cleanup);

test("undo and redo shortcuts use physical keys while text editors keep native undo", () => {
    const calls: string[] = [];
    function Harness() {
        useUndoRedoShortcuts({
            enabled: true,
            onUndo: () => calls.push("undo"),
            onRedo: () => calls.push("redo"),
        });
        return <input aria-label="editor" />;
    }
    const { getByLabelText } = render(<Harness />);
    fireEvent.keyDown(window, { code: "KeyZ", key: "я", ctrlKey: true });
    fireEvent.keyDown(window, { code: "KeyY", ctrlKey: true });
    fireEvent.keyDown(window, { code: "KeyZ", ctrlKey: true, shiftKey: true });
    fireEvent.keyDown(getByLabelText("editor"), { code: "KeyZ", ctrlKey: true });
    expect(calls).toEqual(["undo", "redo", "redo"]);
});
