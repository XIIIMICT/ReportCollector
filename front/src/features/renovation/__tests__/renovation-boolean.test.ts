import { expect, test } from "bun:test";

import { nextRenovationBoolean } from "../renovation-boolean";

test("rapid clicks advance the nullable cycle instead of re-sending one stale value", () => {
    // The grid renders from the server value until PATCH → refresh lands. Without
    // the pending map every click in this window computed the same next value.
    const pending = new Map<string, boolean | null>();
    const key = "row/field";
    const serverValue = false;
    const commits: Array<boolean | null> = [];
    for (let click = 0; click < 5; click += 1) {
        // An explicit `undefined` check: a pending NULL means «пусто», not
        // "fall back to the stale server value".
        const displayed = pending.has(key) ? pending.get(key)! : serverValue;
        const next = nextRenovationBoolean(displayed, true);
        pending.set(key, next);
        commits.push(next);
    }
    expect(commits).toEqual([null, true, false, null, true]);
});

test("a plain boolean still toggles", () => {
    expect(nextRenovationBoolean(false, false)).toBe(true);
    expect(nextRenovationBoolean(true, false)).toBe(false);
    expect(nextRenovationBoolean(null, false)).toBe(true);
});
