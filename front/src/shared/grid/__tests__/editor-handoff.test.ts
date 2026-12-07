import { expect, test } from "bun:test";

import { consumeEditorHandoff, markEditorHandoff } from "../editor-handoff";

test("a handoff mark is consumed once by the matching editor", () => {
    markEditorHandoff({ prop: "productGroupId", row: 0 });
    expect(consumeEditorHandoff("productGroupId", 0)).toBe(true);
    expect(consumeEditorHandoff("productGroupId", 0)).toBe(false);
});

test("a mark survives an editor for another cell until its target consumes it", () => {
    markEditorHandoff({ prop: "productGroupId", row: 1 });
    expect(consumeEditorHandoff("userValue", 1)).toBe(false);
    expect(consumeEditorHandoff("productGroupId", 1)).toBe(true);
});

test("the newest mark replaces an unconsumed one", () => {
    markEditorHandoff({ prop: "productGroupId", row: 0 });
    markEditorHandoff({ prop: "orgId", row: 2 });
    expect(consumeEditorHandoff("productGroupId", 0)).toBe(false);
    expect(consumeEditorHandoff("orgId", 2)).toBe(true);
});
