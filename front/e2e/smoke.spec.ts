import { expect, test } from "@playwright/test";

import { expectKnownGridOwnershipOnly, expectNoWcagViolations } from "./helpers/a11y";
import { loginAsTestUser } from "./helpers/test-users";

test("header support control stays a visible mailto link", async ({ page }) => {
    await loginAsTestUser(page, "admin");
    await page.goto("/renovation");
    const link = page.locator(".app-header .support-link");
    await expect(link).toBeVisible({ timeout: 30000 });
    // The recipient differs by stand (synthetic in CI, real in dev), so guard
    // the contract instead of a mailbox. Never click: no mail client in e2e.
    const href = await link.getAttribute("href");
    expect(href).toBeTruthy();
    const mailto = new URL(href!);
    expect(mailto.protocol).toBe("mailto:");
    expect(mailto.pathname).toContain("@");
    expect(mailto.searchParams.get("subject")).toBe("Обращение по РепортКоллектор Ремонт");
    await expect(link).toHaveAttribute(
        "aria-label",
        "Связаться с разработчиком по проекту «Ремонт»",
    );
});

test("reduced-motion disables app-owned transitions", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await loginAsTestUser(page, "admin");
    await page.goto("/");
    await expect(page.locator(".app-shell")).toBeVisible({ timeout: 30000 });
    const styles = await page.evaluate(() => {
        const node = document.querySelector(".app-header");
        if (!node) throw new Error("app-header is missing");
        const style = getComputedStyle(node);
        return { transition: style.transitionDuration, animation: style.animationName };
    });
    expect(styles.transition).toBe("0s");
    expect(styles.animation).toBe("none");
});

test("reduced motion makes every app-owned animated surface instant", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await loginAsTestUser(page, "admin");
    await page.goto("/renovation");
    await expect(page.locator(".renovation-grid__header-slot")).toBeVisible({ timeout: 30000 });

    const surfaces = await page.evaluate(() => {
        const selectors = [
            "html",
            ".app-header",
            ".app-body",
            ".table-toolbar",
            ".table-footer",
            ".form-status__selection",
            ".toolbar-collapse",
            ".archive-autocomplete",
            ".action-bar > *",
            ".expandable-button",
            ".expandable-button__label",
            ".renovation-grid__header-slot",
            ".renovation-grid__header-cell",
            ".renovation-grid__header-label",
            ".renovation-grid__number-label",
            ".renovation-grid__corner-label",
            ".header-filter-button",
            ".report-header__title",
        ];
        return selectors.flatMap((selector) => {
            const node = document.querySelector(selector);
            if (!node) return [];
            const style = getComputedStyle(node);
            return [
                {
                    selector,
                    transitions: style.transitionDuration.split(",").map((value) => value.trim()),
                    animation: style.animationName,
                },
            ];
        });
    });
    // The selector list is deliberately broader than the DOM on one route: a
    // dropped rule must fail here, not silently pass because its node was absent.
    expect(surfaces.length).toBeGreaterThanOrEqual(15);
    for (const surface of surfaces) {
        expect(
            surface.transitions.every((value) => value === "0s"),
            surface.selector,
        ).toBe(true);
        expect(surface.animation, surface.selector).toBe("none");
    }
});

test("action-bar controls keep accessible names and native disabled semantics", async ({
    page,
}) => {
    await loginAsTestUser(page, "admin");
    await page.goto("/renovation");
    await expect(page.locator(".action-bar")).toBeVisible({ timeout: 30000 });
    const controls = await page.evaluate(() =>
        [...document.querySelectorAll<HTMLButtonElement>(".action-bar button")].map((button) => ({
            label: button.getAttribute("aria-label"),
            disabled: button.disabled,
            tabIndex: button.getAttribute("tabindex"),
        })),
    );
    expect(controls.length).toBeGreaterThan(3);
    for (const control of controls) {
        expect(control.label, "every action needs an accessible name").toBeTruthy();
        // HeroUI uses the native disabled state; `aria-disabled` is optional.
        // Disabled controls stay out of the tab order (no explicit positive
        // tabindex); enabled ones keep the natural one.
        if (control.disabled) {
            expect(control.tabIndex === null || control.tabIndex === "-1").toBe(true);
        } else {
            expect(control.tabIndex === null || control.tabIndex === "0").toBe(true);
        }
    }
});

test("reduced motion suppresses HeroUI overlay keyframes and keeps keyboard focus", async ({
    page,
}) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await loginAsTestUser(page, "admin");
    await page.goto("/renovation");
    await expect(page.locator(".app-shell")).toBeVisible({ timeout: 30000 });
    // Capture at the source: computed `animation-name` at an arbitrary sample
    // time would miss a 100-150 ms enter/exit keyframe entirely.
    await page.evaluate(() => {
        type AnimationWindow = Window & { __overlayAnimations?: string[] };
        const target = window as unknown as AnimationWindow;
        target.__overlayAnimations = [];
        document.addEventListener(
            "animationstart",
            (event) => {
                const name = (event as AnimationEvent).animationName;
                if (name.startsWith("heroui-overlay-")) target.__overlayAnimations?.push(name);
            },
            true,
        );
    });
    const button = page.getByRole("button", { name: "Вид таблицы", exact: true });
    await expect(button).toBeVisible({ timeout: 15000 });
    await button.focus();
    await expect(button).toHaveAttribute("data-focus-visible", "true");
    await page.keyboard.press("Enter");
    const menu = page.locator(".view-strip-popover");
    await expect(menu).toBeVisible({ timeout: 5000 });
    await expect(button).toHaveAttribute("aria-expanded", "true");
    const entered = await page.evaluate(
        () => (window as unknown as { __overlayAnimations?: string[] }).__overlayAnimations ?? [],
    );
    expect(entered).toEqual([]);
    await page.keyboard.press("Escape");
    await expect(menu).toHaveCount(0, { timeout: 3000 });
    // Dismissal must return focus to the trigger and leave no focus inside the
    // portal that React Aria removed.
    await expect(button).toBeFocused();
    expect(
        await page.evaluate(() =>
            [
                ...document.querySelectorAll("[data-slot='popover'], [data-slot='dropdown-menu']"),
            ].some((node) => node.contains(document.activeElement)),
        ),
    ).toBe(false);
});

test("renovation single-cell edit persists and Ctrl+A stays disabled", async ({ page }) => {
    await loginAsTestUser(page, "admin");
    await page.goto("/renovation");
    await expect(page.locator("revogr-data .rgCell").first()).toBeVisible({ timeout: 30000 });
    // The direct-child count sits right after «Тип строки» and is sortable.
    await expect(
        page.locator(".renovation-grid__header-slot").getByText("Число вложенных записей", {
            exact: true,
        }),
    ).toBeVisible();
    // The first chunk arrives asynchronously: take the row once it is loaded.
    // The plan OPENS AT ITS TAIL (rows are appended at the end), so this is not
    // «№» 1 — the real position is kept alongside the id.
    await expect
        .poll(
            () =>
                page.evaluate(async () => {
                    const grid = document.querySelector("revo-grid");
                    if (!grid) return 0;
                    const rows = await grid.getVisibleSource("rgRow");
                    return rows.filter((row) => row && row.id).length;
                }),
            { timeout: 20000 },
        )
        .toBeGreaterThan(0);
    const target = await page.evaluate(async () => {
        const grid = document.querySelector("revo-grid")!;
        const rows = await grid.getVisibleSource("rgRow");
        // Virtual aggregate rows lead the grid and are read-only; edit a
        // real detail row so its UUID reaches PATCH.
        const row = rows.find(
            (candidate) =>
                candidate && candidate.id && !String(candidate.id).startsWith("aggregate:"),
        );
        return { rowId: String(row.id), position: Number(row.__position ?? 1) };
    });
    const rowId = target.rowId;
    await page.evaluate(async () => {
        const grid = document.querySelector("revo-grid")!;
        const columns = await grid.getColumns();
        const columnIndex = columns.findIndex((column) => column.prop === "process_position");
        if (columnIndex < 0) throw new Error("Missing process_position");
        const rows = await grid.getVisibleSource("rgRow");
        const rowIndex = rows.findIndex(
            (row) => row && row.id && !String(row.id).startsWith("aggregate:"),
        );
        // `setCellEdit` opens the editor directly — on revo-grid 4.31 the old
        // `setCellsFocus(...)` + `Enter` left focus on the body and never mounted
        // `revogr-edit`. Both calls share ONE evaluate: scrolling re-renders the
        // grid and would drop the editor's focus.
        await grid.scrollToColumnIndex(columnIndex);
        await grid.setCellEdit(rowIndex, "process_position");
    });
    const editor = page.locator("revogr-edit input, revogr-edit textarea").first();
    await expect(editor).toBeVisible();
    // The editor mounts before it accepts input: type only once it holds focus,
    // or `fill` lands nowhere and Enter commits the unchanged value.
    await expect(editor).toBeFocused();
    // A fresh value per run: the grid skips a commit when the text equals what
    // is already stored.
    const value = `CI renovation ${Date.now()}`;
    const saved = page.waitForResponse(
        (response) =>
            response.url().includes("/api/renovation/plan?") &&
            response.request().method() === "PATCH",
        { timeout: 15000 },
    );
    await editor.fill(value);
    await expect(editor).toHaveValue(value);
    await editor.press("Enter");
    expect((await saved).ok()).toBe(true);
    await page.reload();
    await expect(page.locator("revogr-data .rgCell").first()).toBeVisible({ timeout: 30000 });
    // The grid re-opens at its remembered (or tail) position: jump to the row's
    // «№» first, then read it back by id.
    await page.evaluate(async (position) => {
        const grid = document.querySelector("revo-grid")!;
        await grid.scrollToRow(position - 1);
    }, target.position);
    await expect
        .poll(
            () =>
                page.evaluate(async (id) => {
                    const grid = document.querySelector("revo-grid");
                    if (!grid) return null;
                    const row = (await grid.getVisibleSource("rgRow")).find(
                        (candidate) => candidate.id === id,
                    );
                    return row ? (row.process_position ?? "") : null;
                }, rowId),
            { timeout: 25000 },
        )
        .toBe(value);
    await page.evaluate(async () => {
        const grid = document.querySelector("revo-grid")!;
        const columns = await grid.getColumns();
        const index = columns.findIndex((column) => column.prop === "process_position");
        await grid.setCellsFocus({ x: index, y: 0 }, { x: index, y: 0 });
        await grid.refresh();
    });
    const readRange = () =>
        page.evaluate(() => document.querySelector("revo-grid")!.getSelectedRange());
    const before = await readRange();
    expect(before).not.toBeNull();
    await page.keyboard.press("Control+A");
    await expect.poll(readRange).toEqual(before);
});

test("production forms load and a price edit survives reload", async ({ page }) => {
    await loginAsTestUser(page, "admin");
    await page.goto("/renovation");
    await expect(page.locator("revogr-data .rgCell").first()).toBeVisible({ timeout: 30000 });
    await page.goto("/raw-materials");
    await expect(page.getByRole("tab", { name: "Цены" })).toBeVisible({ timeout: 30000 });
    const pricesLoaded = page.waitForResponse(
        (response) =>
            response.url().includes("/api/raw-materials/prices") &&
            response.request().method() === "GET",
    );
    await page.getByRole("tab", { name: "Цены" }).click();
    expect((await pricesLoaded).ok()).toBe(true);
    // The first two price columns are pinned into a separate viewport; the
    // editable business-plan values are in the scrollable `rgCol` section.
    const cell = page
        .locator("revogr-viewport-scroll.rgCol revogr-data .rgRow")
        .first()
        .locator(".rgCell")
        .nth(2); // Объём, т
    await expect(cell).toBeVisible();
    const rowId = await page.evaluate(async () => {
        const grid = document.querySelector("revo-grid")!;
        const rows = await grid.getVisibleSource("rgRow");
        return String(rows[0].id);
    });
    const response = await page.request.get("/api/raw-materials/prices");
    expect(response.ok()).toBe(true);
    const prices = (await response.json()) as {
        id: string;
        businessPlanQuantityTons: number | null;
    }[];
    const original = String(prices.find((row) => row.id === rowId)!.businessPlanQuantityTons ?? "");
    await expect.poll(async () => (await cell.innerText()).replace(/\s/g, "")).toBe(original);
    const value = original === "4242" ? "4343" : "4242";
    await expect(page.locator(".form-status__dot--online")).toBeVisible();
    // Move DOM focus off the tab button before sending the grid's Enter.
    await cell.click();
    await page.evaluate(async () => {
        const grid = document.querySelector("revo-grid")!;
        const columns = await grid.getColumns();
        const index = columns.findIndex((column) => column.prop === "businessPlanQuantityTons");
        if (index < 0) throw new Error("Missing businessPlanQuantityTons");
        await grid.setCellsFocus({ x: index, y: 0 }, { x: index, y: 0 });
        await grid.refresh();
    });
    // The status spells a single-cell selection as «столбец N, строка M» — the
    // column NUMBER of the form, 1-based («Объём, т» is the 5th). It used to show
    // the column label; the shared selection label now prefers the number, so
    // the assertion follows the current contract.
    await expect(page.locator(".form-status__selection")).toContainText("столбец 5");
    // Open the editor programmatically: a `dblclick` races with the grid's own
    // selection handling (and the focus moved by the click above).
    await page.evaluate(async () => {
        const grid = document.querySelector("revo-grid")!;
        await grid.setCellEdit(0, "businessPlanQuantityTons");
    });
    const editor = page.locator("revogr-edit input, revogr-edit textarea").first();
    await expect(editor).toBeVisible();
    await expect(editor).toBeFocused();
    const saved = page.waitForResponse(
        (response) =>
            response.url().includes("/api/raw-materials/prices") &&
            response.request().method() === "PATCH",
        { timeout: 15000 },
    );
    await editor.fill(value);
    await expect(editor).toHaveValue(value);
    await editor.press("Enter");
    expect((await saved).ok()).toBe(true);
    const undone = page.waitForResponse(
        (response) =>
            response.url().includes("/api/raw-materials/undo?") &&
            response.request().method() === "POST",
    );
    await page.getByRole("button", { name: "Отменить действие", exact: true }).click();
    expect((await undone).ok()).toBe(true);
    await expect.poll(async () => (await cell.innerText()).replace(/\s/g, "")).toBe(original);
    const redone = page.waitForResponse(
        (response) =>
            response.url().includes("/api/raw-materials/redo?") &&
            response.request().method() === "POST",
    );
    await page.getByRole("button", { name: "Повторить действие", exact: true }).click();
    expect((await redone).ok()).toBe(true);
    await page.reload();
    await page.getByRole("tab", { name: "Цены" }).click();
    await expect.poll(async () => (await cell.innerText()).replace(/\s/g, "")).toBe(value);
});

// ── C1: automated WCAG 2 / 2.1 A/AA scans of real states ───────────────────
// All scans run in the existing `smoke` project, so CI's discovery guard keeps
// the same ten spec basenames. States are reached through web-first assertions
// and deterministic synthetic data on the reserved `.test` identities; no rule
// is disabled and no sleep is used as evidence. See docs/ACCESSIBILITY.md.

test("axe: authenticated shell and renovation workspace satisfy WCAG 2/2.1 A/AA", async ({
    page,
}) => {
    await loginAsTestUser(page, "admin");
    await page.goto("/");
    await expect(page.locator(".app-shell")).toBeVisible({ timeout: 30000 });
    await expectKnownGridOwnershipOnly(page);
    await expectNoWcagViolations(page, "authenticated shell");

    await page.goto("/renovation");
    await expect(page.locator("revogr-data .rgCell").first()).toBeVisible({ timeout: 30000 });
    await expectNoWcagViolations(page, "renovation workspace");

    // A second project workspace: the unselected section tabs used to fall
    // below the contrast floor once the tab transition settled.
    await page.goto("/raw-materials");
    await page.getByRole("tab", { name: "Цены", exact: true }).click();
    await expect(page.locator("revogr-data .rgCell").first()).toBeVisible({ timeout: 30000 });
    await expectNoWcagViolations(page, "raw-materials prices workspace");
});

test("axe: renovation funnel and view-menu overlays satisfy WCAG 2/2.1 A/AA", async ({ page }) => {
    await loginAsTestUser(page, "admin");
    await page.goto("/renovation");
    await expect(page.locator("revogr-data .rgCell").first()).toBeVisible({ timeout: 30000 });

    // The funnel is opacity-hidden until its header is hovered; dispatch the
    // click on the button itself instead of pointing at a possibly covered box.
    await page
        .locator(".renovation-grid__header-cell .header-filter-button")
        .first()
        .evaluate((element) => (element as HTMLButtonElement).click());
    await expect(page.locator(".column-filter__popover")).toBeVisible({ timeout: 15000 });
    await expectNoWcagViolations(page, "open renovation header funnel");
    await page.keyboard.press("Escape");
    await expect(page.locator(".column-filter__popover")).toHaveCount(0);

    const view = page.getByRole("button", { name: "Вид таблицы", exact: true });
    await view.focus();
    await view.press("Enter");
    await expect(page.locator(".view-strip-popover")).toBeVisible({ timeout: 5000 });
    await expectNoWcagViolations(page, "open renovation view menu");
    await page.keyboard.press("Escape");
    await expect(page.locator(".view-strip-popover")).toHaveCount(0);
});

test("axe: profile dialog and its validation state satisfy WCAG 2/2.1 A/AA", async ({ page }) => {
    await loginAsTestUser(page, "admin");
    await page.goto("/");
    await expect(page.locator(".profile-pill")).toBeVisible({ timeout: 30000 });
    await page.locator(".profile-pill").click();
    const dialog = page.getByRole("dialog").filter({ hasText: "Профиль" });
    await expect(dialog).toBeVisible({ timeout: 10000 });
    await expectNoWcagViolations(page, "profile dialog");

    // The validation state only exists in local-auth mode; the isolated stand
    // is always KEYCLOAK_ENABLED=false. Fail loudly if that precondition drifts.
    const config = await page.request.get("/api/auth/config");
    expect(config.ok()).toBe(true);
    expect((await config.json()) as { keycloakEnabled: boolean }).toMatchObject({
        keycloakEnabled: false,
    });
    const passwords = dialog.locator('input[type="password"]');
    await expect(passwords).toHaveCount(2);
    await passwords.nth(0).fill("NewPass123");
    await passwords.nth(1).fill("Different456");
    await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
    await expect(dialog.locator(".form-error")).toContainText("Введённые пароли не совпадают.");
    await expectNoWcagViolations(page, "profile validation error");

    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(page.locator(".profile-pill")).toBeFocused();
});

test("axe + keyboard: action-bar focus, no trap and menu focus return", async ({ page }) => {
    await loginAsTestUser(page, "admin");
    await page.goto("/renovation");
    await expect(page.locator(".action-bar")).toBeVisible({ timeout: 30000 });

    const enabled = page.locator(".action-bar button:not([disabled])");
    // The bar mounts its controls as the grid becomes ready; wait for a stable
    // inventory instead of snapshotting a half-mounted action group.
    await expect.poll(() => enabled.count(), { timeout: 15000 }).toBeGreaterThanOrEqual(3);
    const count = await enabled.count();
    for (let index = 0; index < count; index += 1) {
        const button = enabled.nth(index);
        await button.focus();
        await expect(button).toBeFocused();
        expect(
            await button.evaluate((element) => getComputedStyle(element).outlineStyle),
            `focus indicator on action ${await button.getAttribute("aria-label")}`,
        ).toBe("solid");
    }
    // Tab past the last enabled action must eventually leave the bar: no trap.
    // Disabled HeroUI buttons keep tabindex=0 but are skipped by the browser,
    // so allow a few presses rather than assuming a fixed button count.
    let leftActionBar = false;
    for (let press = 0; press < count + 3; press += 1) {
        await page.keyboard.press("Tab");
        const inside = await page.evaluate(() => {
            const active = document.activeElement;
            return active instanceof Element && active.closest(".action-bar") !== null;
        });
        if (!inside) {
            leftActionBar = true;
            break;
        }
    }
    expect(leftActionBar, "Tab must eventually leave the action bar").toBe(true);

    // A disabled action stays inoperable: Enter cannot activate it.
    const disabled = page.locator(".action-bar button[disabled]").first();
    await expect(disabled).toBeDisabled();
    const dialogsBefore = await page.locator('[role="dialog"], [role="alertdialog"]').count();
    await disabled.evaluate((element) => (element as HTMLButtonElement).click());
    await expect(page.locator('[role="dialog"], [role="alertdialog"]')).toHaveCount(dialogsBefore);

    const view = page.getByRole("button", { name: "Вид таблицы", exact: true });
    await view.focus();
    await view.press("Enter");
    await expect(page.locator(".view-strip-popover")).toBeVisible({ timeout: 5000 });
    await expectNoWcagViolations(page, "keyboard-opened view menu");
    await page.keyboard.press("Escape");
    await expect(page.locator(".view-strip-popover")).toHaveCount(0);
    await expect(view).toBeFocused();
});

test("axe: narrow viewport shell and renovation grid satisfy WCAG 2/2.1 A/AA", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await loginAsTestUser(page, "admin");
    await page.goto("/");
    await expect(page.locator(".app-shell")).toBeVisible({ timeout: 30000 });
    await expectKnownGridOwnershipOnly(page);
    await expectNoWcagViolations(page, "narrow authenticated shell");

    await page.goto("/renovation");
    await expect(page.locator("revogr-data .rgCell").first()).toBeVisible({ timeout: 30000 });
    await expectNoWcagViolations(page, "narrow renovation workspace");
});

test("mappings workspace opens the main table and read-only dictionaries", async ({ page }) => {
    test.setTimeout(90000);
    await loginAsTestUser(page, "admin");
    await page.goto("/mappings");
    await expect(
        page.getByRole("tab", { name: "Мэппинги номенклатурных групп", exact: true }),
    ).toBeVisible({ timeout: 30000 });
    await expect(page.locator("revogr-data .rgCell").first()).toBeVisible({ timeout: 30000 });
    await expect(
        page.getByRole("tab", { name: "Мэппинги продуктов и производителей", exact: true }),
    ).toBeVisible();
    for (const name of [
        "Мэппинги продуктов и производителей",
        "Номенклатура",
        "Единицы измерения",
        "Активы",
        "Пользователи",
    ]) {
        await page.getByRole("tab", { name, exact: true }).click();
        await expect(page.locator("revogr-data .rgCell").first()).toBeVisible({ timeout: 30000 });
        if (name === "Номенклатура" || name === "Единицы измерения") {
            await expect(
                page
                    .locator("revo-grid")
                    .getByText("Число вложенных записей", { exact: true })
                    .first(),
            ).toBeVisible();
        }
    }
    await expectNoWcagViolations(page, "mappings workspace");
});

test("logistics dictionaries show nomenclature, the country card and «Ветка»", async ({ page }) => {
    await loginAsTestUser(page, "admin");
    await page.goto("/logistics");
    const nomenclature = page.getByRole("tab", { name: "Номенклатура", exact: true });
    await expect(nomenclature).toBeVisible({ timeout: 30000 });
    const tabs = await page.locator('[role="tab"]').allTextContents();
    // The new tab sits immediately before «Страны», like in the mappings form.
    expect(tabs.indexOf("Номенклатура")).toBeLessThan(tabs.indexOf("Страны"));

    // The rates grid uses the product-group reference and its two computed
    // cells; the retired hazard-class column is gone.
    await page.getByRole("tab", { name: "Ставки", exact: true }).click();
    const grid = page.locator("revo-grid");
    for (const label of ["Номенклатурная группа", "Опасный", "ЕТСНГ", "Индикатив"]) {
        await expect(grid.getByText(label, { exact: true }).first()).toBeVisible();
    }
    await expect(grid.getByText("Класс опасности", { exact: true })).toHaveCount(0);

    await nomenclature.click();
    await expect(page.locator("revogr-data .rgCell").first()).toBeVisible({ timeout: 30000 });
    await expect(
        page.locator("revo-grid").getByText("Число вложенных записей", { exact: true }).first(),
    ).toBeVisible();

    await page.getByRole("tab", { name: "Страны", exact: true }).click();
    for (const label of [
        "Краткое наименование",
        "Полное наименование",
        "Альфа-2",
        "Альфа-3",
        "СНГ",
        "ЕАЭС",
        "БРИКС",
        "ЕС",
    ]) {
        await expect(
            page.locator("revo-grid").getByText(label, { exact: true }).first(),
        ).toBeVisible();
    }

    // The RF-subject tab follows «Страны»; the old transport tab label is gone.
    expect(tabs.indexOf("Субъекты РФ")).toBeGreaterThan(tabs.indexOf("Страны"));
    expect(tabs).toContain("Пункты отправки/доставки");
    expect(tabs).toContain("Типы транспорта и подвижного состава");
    expect(tabs).not.toContain("Типы ТС и перевозки");

    await page.getByRole("tab", { name: "Субъекты РФ", exact: true }).click();
    for (const label of [
        "Краткое наименование округа",
        "Полное наименование округа",
        "Код субъекта",
        "Краткое наименование субъекта",
        "Полное наименование субъекта",
    ]) {
        await expect(
            page.locator("revo-grid").getByText(label, { exact: true }).first(),
        ).toBeVisible();
    }

    await page.getByRole("tab", { name: "Пункты отправки/доставки", exact: true }).click();
    for (const label of ["Наименование", "Тип пункта", "Регион (для РФ)", "Станция"]) {
        await expect(
            page.locator("revo-grid").getByText(label, { exact: true }).first(),
        ).toBeVisible();
    }

    const routePointColumns = await page.evaluate(async () =>
        (await document.querySelector("revo-grid")!.getColumns()).map((column) => column.prop),
    );
    expect(routePointColumns).toEqual(expect.arrayContaining(["street", "building", "address"]));
    expect(routePointColumns).not.toContain("transportTypeName");

    await page.getByRole("tab", { name: "Активы", exact: true }).click();
    await expect(
        page.locator("revo-grid").getByText("Ветка", { exact: true }).first(),
    ).toBeVisible();
});

test("logistics removes the confirmed rate from the open grid", async ({ page }) => {
    await loginAsTestUser(page, "admin");
    const dict = async (name: string) => {
        const response = await page.request.get(`/api/logistics/dictionaries/${name}`);
        expect(response.ok()).toBe(true);
        return (await response.json()).rows;
    };
    const [orgs, countries, transports] = await Promise.all([
        dict("orgs"),
        dict("countries"),
        dict("transport-types"),
    ]);
    const view = page.waitForResponse(
        (response) => new URL(response.url()).pathname === "/api/logistics/rates" && response.ok(),
    );
    await page.goto("/logistics");
    const { periodDate } = await (await view).json();
    const sea = transports.find(
        (row: { transportType: string }) => row.transportType === "Морской",
    );
    const created = await page.request.post("/api/logistics/rates", {
        data: {
            periodDate,
            assetId: orgs[0].id,
            countryFromId: countries[0].id,
            countryToId: countries[1].id,
            transportTypeId: sea.transportTypeId,
            loadingTons: 17,
            priceKind: "INDICATIVE",
            freightRateRub: 100,
        },
    });
    expect(created.ok(), await created.text()).toBe(true);
    const { id } = await created.json();
    try {
        await page.reload();
        const rowIndex = () =>
            page.evaluate(async (rateId) => {
                const grid = document.querySelector("revo-grid");
                if (!grid) return -1;
                return (await grid.getVisibleSource("rgRow")).findIndex(
                    (row) => row?.id === rateId,
                );
            }, id);
        await expect.poll(rowIndex).toBeGreaterThanOrEqual(0);
        const index = await rowIndex();
        await page.locator(`revogr-row-headers .rgCell[data-rgrow="${index}"] button`).click();
        await page.getByRole("button", { name: /^Удалить (запись|строку)$/ }).click();
        const dialog = page.getByRole("alertdialog", { name: "Удалить запись?" });
        await expect(dialog).toBeVisible();
        const deleted = page.waitForResponse(
            (response) =>
                response.request().method() === "DELETE" &&
                response.url().includes(`/api/logistics/rates/${id}`),
        );
        await dialog.getByRole("button", { name: "Удалить", exact: true }).click();
        expect((await deleted).status()).toBe(204);
        await expect(dialog).toBeHidden();
        await expect.poll(rowIndex).toBe(-1);
    } finally {
        await page.request.delete(`/api/logistics/rates/${id}`);
    }
});
