import { AxeBuilder } from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

/**
 * Explicit ruleset for every scan in this suite. `withTags` selects rules
 * tagged with any of these axe tags; it never implies "accessible" — axe has
 * no layout/point-of-view model and cannot replace the manual keyboard review
 * recorded in `docs/ACCESSIBILITY.md`.
 */
export const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] as const;

/**
 * The single narrow third-party exception. RevoGrid's own WCAG layer renders a
 * bookkeeping `role="row"` whose header cells are attached with `aria-owns`
 * across the virtual tree. axe 4.14.1 does not credit those owned nodes as the
 * row's required children, so it reports `aria-required-children` on that one
 * generated node even though every referenced id resolves to a real
 * `role="columnheader"`. Verified in Chromium on 2026-11-28; the proof is
 * asserted by `expectKnownGridOwnershipOnly`. Only this node is excluded — the
 * rule stays enabled everywhere else and no rule is disabled globally.
 */
export const GRID_OWNERSHIP_ROW_SELECTOR =
    'div[role="row"][aria-rowindex][aria-owns^="revo-a11y-header-"]';

export async function expectKnownGridOwnershipOnly(page: Page): Promise<void> {
    const ownership = await page.evaluate((selector) => {
        const nodes = [...document.querySelectorAll(selector)];
        return nodes.map((node) => ({
            ids: (node.getAttribute("aria-owns") ?? "").split(" ").filter(Boolean),
            roles: (node.getAttribute("aria-owns") ?? "")
                .split(" ")
                .filter(Boolean)
                .map((id) => document.getElementById(id)?.getAttribute("role") ?? null),
        }));
    }, GRID_OWNERSHIP_ROW_SELECTOR);
    expect(
        ownership.length,
        "only RevoGrid's generated ownership row is excepted",
    ).toBeLessThanOrEqual(1);
    const [only] = ownership;
    if (only) {
        expect(only.ids.length).toBeGreaterThan(0);
        expect(only.roles.every((role) => role === "columnheader")).toBe(true);
    }
}

/**
 * Wait for a settled UI instead of sleeping. Web-first assertions in each test
 * establish the state; this only drains short React Aria overlay transitions
 * so axe never samples a half-faded popover. RevoGrid renders through its own
 * frame loop, so two animation frames are requested before the check.
 */
async function drainAnimations(page: Page): Promise<void> {
    await page.evaluate(
        () =>
            new Promise<void>((resolve) => {
                requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
            }),
    );
    await page.waitForFunction(
        () =>
            document.getAnimations().every((animation) => {
                // HeroUI's ScrollShadow registers fade keyframes with an
                // intrinsic ("auto") duration that never leaves "running"
                // (verified in Chromium 2026-11-28). They are not a
                // transition of the state under test; finite-duration
                // overlay animations must still settle.
                if (animation.effect?.getTiming().duration === "auto") return true;
                return animation.playState !== "running";
            }),
        undefined,
        { timeout: 10_000 },
    );
}

export async function waitForSettledUi(page: Page): Promise<void> {
    await page.locator(".app-shell").waitFor({ state: "visible" });
    // Two passes: a grid/tab state change can start a short CSS transition on
    // the frame AFTER the web-first assertion resolved. A single drain can
    // therefore sample a half-transitioned label (false color-contrast).
    await drainAnimations(page);
    await drainAnimations(page);
}

/**
 * Scan the whole document (portals included) with the explicit WCAG ruleset.
 * Failures list the rule, impact and targets so a regression is diagnosable
 * from the Playwright report alone. No rule is disabled or filtered here.
 */
export async function expectNoWcagViolations(page: Page, state: string): Promise<void> {
    await waitForSettledUi(page);
    const { violations } = await new AxeBuilder({ page })
        .withTags([...WCAG_TAGS])
        .exclude(GRID_OWNERSHIP_ROW_SELECTOR)
        .analyze();
    const findings = violations.map((violation) => ({
        rule: violation.id,
        impact: violation.impact,
        help: violation.help,
        targets: violation.nodes.map((node) => node.target.join(" ")),
    }));
    expect(findings, `${state}: axe WCAG 2/2.1 A/AA findings`).toEqual([]);
}
