import { expect, test } from "bun:test";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const SOURCE_ROOT = join(import.meta.dir, "..");
// Only the `eslint-disable...` spelling is a React Compiler bailout; the
// `oxlint-disable...` spelling is honoured by the linter alone (one remaining
// false positive in data-grid relies on it).
// Split so this guard does not flag itself.
const BANNED = [`eslint-${"disable-next-line react-hooks/exhaustive-deps"}`];

function sourceFiles(directory: string): string[] {
    return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
        const path = join(directory, entry.name);
        if (entry.isDirectory()) return sourceFiles(path);
        return /\.(ts|tsx)$/.test(entry.name) ? [path] : [];
    });
}

test("no source file suppresses the effect-dependency rule", () => {
    // React Compiler treats these suppressions as a hard bailout for the whole
    // component, so a "harmless" one-line comment silently disables all of the
    // compiler's memoization for that component. Mount-only effects capture
    // their values in refs instead (see the theme effects in the workspaces).
    const offenders = sourceFiles(SOURCE_ROOT).flatMap((file) => {
        const content = readFileSync(file, "utf8");
        return BANNED.filter((directive) => content.includes(directive)).map(
            (directive) => `${file}: ${directive}`,
        );
    });
    expect(offenders).toEqual([]);
});
