import type { EditorCtr, EditorType, HyperFunc, VNode } from "@revolist/react-datagrid";
import { createElement, type ComponentType } from "react";
import { createRoot, type Root } from "react-dom/client";

import { consumeEditorHandoff } from "./editor-handoff";

/** React editor bridge with teardown outside the parent React commit. */
export function reactEditor(
    Component: ComponentType<EditorType & { handoff?: boolean }>,
): EditorCtr {
    return function (column, save, close) {
        // Consume once per editor instance: a handoff mark belongs to the very
        // editor that `setCellEdit()` opens, and must not survive to a later
        // ordinary edit. All editors read it, so a mark for a non-SmartSelect
        // cell is dropped here instead of leaking.
        const handoff = consumeEditorHandoff(String(column.prop), column.rowIndex);
        let host: HTMLElement | null = null;
        let mount: HTMLElement | null = null;
        let root: Root | null = null;
        const dispose = () => {
            // Clear ownership synchronously: detached roots must never be
            // reused, and ref(null) + disconnectedCallback may both run.
            const detached = root;
            root = null;
            host = null;
            // A Stencil ref may reuse its host before the deferred unmount.
            // Give every root its own mount so old cleanup cannot erase new UI.
            mount?.remove();
            mount = null;
            if (detached) queueMicrotask(() => detached.unmount());
        };
        return {
            column,
            disconnectedCallback: dispose,
            // `applyOnClose` makes RevoGrid autosave the built-in text editor
            // when focus leaves the cell. React editors commit through their
            // own `save` callbacks; refuse the autosave so an editor that was
            // merely dismissed cannot overwrite a cell with `undefined`.
            beforeAutoSave: () => false,
            getValue: () => undefined,
            render(h: HyperFunc<VNode>) {
                return h("span", {
                    key: `${column.prop}-${this.editCell?.rowIndex ?? 0}`,
                    ref: (element: HTMLElement | null) => {
                        if (!element) {
                            dispose();
                            return;
                        }
                        if (element !== host) {
                            dispose();
                            host = element;
                            mount = document.createElement("div");
                            mount.style.display = "contents";
                            element.append(mount);
                            root = createRoot(mount);
                        }
                        root?.render(
                            createElement(Component, {
                                ...this.editCell,
                                column,
                                save,
                                close,
                                handoff,
                            }),
                        );
                    },
                });
            },
        };
    };
}
