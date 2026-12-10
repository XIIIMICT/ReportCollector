import { afterEach, expect, mock, test } from "bun:test";

import type { EditorType } from "@revolist/react-datagrid";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { ReferenceEditor, SelectEditor, UserEmailEditor } from "../grid-editors";

const suggestionPool = [
    { id: "1", email: "ivanov@test.local", fullname: "Иванов Иван" },
    { id: "2", email: "petrov@test.local", fullname: "Петров Пётр" },
    ...Array.from({ length: 23 }, (_, index) => ({
        id: `more-${index}`,
        email: `more${index}@test.local`,
        fullname: `Сотрудник ${index}`,
    })),
];
const suggestMock = mock(
    async (_project: string, _query: string, _signal?: AbortSignal, offset = 0, _limit = 20) =>
        suggestionPool.slice(offset, offset + 20),
);
mock.module("@/shared/api/user-suggestions", () => ({ suggestProjectUsers: suggestMock }));

afterEach(cleanup);

test.each([2, 8])(
    "reference editor with %i options uses the same invisible cell anchor",
    async (count) => {
        const values = Array.from({ length: count }, (_, index) => `Вариант ${index}`);
        const saved: unknown[] = [];
        render(
            <ReferenceEditor
                column={
                    {
                        prop: "value",
                        model: { value: "" },
                        column: { name: "Справочник", source: values },
                    } as unknown as EditorType["column"]
                }
                save={(value) => saved.push(value)}
                close={() => {}}
            />,
        );
        const option = await screen.findByRole("option", { name: "Вариант 0" });
        fireEvent.pointerDown(option);
        fireEvent.pointerUp(option);
        fireEvent.click(option);
        const anchor = document.querySelector(".grid-autocomplete-editor__hidden-trigger");
        expect(anchor).toBeTruthy();
        // Every dropdown is an Autocomplete now — short lists hide their
        // search field, they do not fall back to a plain Select.
        expect(anchor?.getAttribute("data-slot")).toBe("autocomplete-trigger");
        await waitFor(() => expect(saved).toEqual(["Вариант 0"]));
    },
);

test("fixed-option editor uses the same hidden anchor", async () => {
    render(
        <SelectEditor
            column={
                {
                    prop: "role",
                    model: { role: "" },
                    column: { name: "Роль", source: [{ value: "admin", label: "Администратор" }] },
                } as unknown as EditorType["column"]
            }
            save={() => {}}
            close={() => {}}
        />,
    );
    await screen.findByRole("option", { name: "Администратор" });
    expect(
        document
            .querySelector(".grid-autocomplete-editor__hidden-trigger")
            ?.getAttribute("data-slot"),
    ).toBe("autocomplete-trigger");
});

test("fixed-option editor opened by double-click does not auto-commit on search", async () => {
    const saved: unknown[] = [];
    render(
        <SelectEditor
            column={
                {
                    prop: "priceKind",
                    model: { priceKind: "INDICATIVE" },
                    value: "INDICATIVE",
                    column: {
                        name: "Индикатив",
                        source: [
                            { value: "INDICATIVE", label: "Индикатив" },
                            { value: "PRICE", label: "Прайс" },
                        ],
                    },
                } as unknown as EditorType["column"]
            }
            val={undefined}
            save={(value) => saved.push(value)}
            close={() => {}}
        />,
    );
    // No typed seed: typing «П» in the search field leaves a single match, but
    // the editor must wait for an explicit pick instead of saving on its own.
    const search = await screen.findByPlaceholderText("Найти…");
    fireEvent.change(search, { target: { value: "П" } });
    await waitFor(() => expect(screen.queryByRole("option", { name: "Индикатив" })).toBeNull());
    expect(screen.getByRole("option", { name: "Прайс" })).toBeTruthy();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(saved).toEqual([]);
    fireEvent.click(screen.getByRole("option", { name: "Прайс" }));
    await waitFor(() => expect(saved).toEqual(["PRICE"]));
});

test("fixed-option editor seeds its search from the typed character", async () => {
    const saved: unknown[] = [];
    render(
        <SelectEditor
            column={
                {
                    prop: "priceKind",
                    model: { priceKind: "INDICATIVE" },
                    value: "INDICATIVE",
                    column: {
                        name: "Индикатив",
                        source: [
                            { value: "INDICATIVE", label: "Индикатив" },
                            { value: "PRICE", label: "Прайс" },
                        ],
                    },
                } as unknown as EditorType["column"]
            }
            val="П"
            save={(value) => saved.push(value)}
            close={() => {}}
        />,
    );
    // «П» matches only «Прайс», so SmartSelect commits it immediately instead
    // of leaving the old selection intact.
    await waitFor(() => expect(saved).toEqual(["PRICE"]));
});

const UUID = "00000000-0000-0000-0000-000000000202";

test("reference editor opened on a filled cell never seeds the search with the stored UUID", async () => {
    // RevoGrid passes the cell's current value as `val` when the editor is
    // opened by Enter/double-click without any typed character. A UUID must
    // not leak into the search field.
    render(
        <ReferenceEditor
            column={
                {
                    prop: "countryFromId",
                    model: { countryFromId: UUID },
                    value: UUID,
                    column: {
                        name: "Страна отправления",
                        source: ["Беларусь", "Россия"],
                    },
                } as unknown as EditorType["column"]
            }
            val={UUID}
            save={() => {}}
            close={() => {}}
        />,
    );
    const search = await screen.findByPlaceholderText("Найти…");
    expect((search as HTMLInputElement).value).toBe("");
});

test("handoff opens the reference editor with a focused, empty search field", async () => {
    // Enter from the text cell carries that cell's committed `val`. The
    // dictionary editor must open with search forced visible and focused,
    // and must not seed the search from the previous cell's text.
    render(
        <ReferenceEditor
            column={
                {
                    prop: "productGroupId",
                    model: { productGroupId: "" },
                    value: "",
                    column: {
                        name: "Справочное значение",
                        source: ["Группа А", "Группа Б"],
                    },
                } as unknown as EditorType["column"]
            }
            val="Мука пшеничная"
            handoff
            save={() => {}}
            close={() => {}}
        />,
    );
    const search = await screen.findByPlaceholderText("Найти…");
    expect((search as HTMLInputElement).value).toBe("");
    expect(search.hidden).toBe(false);
    await waitFor(() => expect(document.activeElement).toBe(search));
});

test("fixed-option editor opened on a filled cell never seeds the search with the stored value", async () => {
    render(
        <SelectEditor
            column={
                {
                    prop: "priceKind",
                    model: { priceKind: "INDICATIVE" },
                    value: "INDICATIVE",
                    column: {
                        name: "Индикатив",
                        source: [
                            { value: "INDICATIVE", label: "Индикатив" },
                            { value: "PRICE", label: "Прайс" },
                        ],
                    },
                } as unknown as EditorType["column"]
            }
            val="INDICATIVE"
            save={() => {}}
            close={() => {}}
        />,
    );
    const search = await screen.findByPlaceholderText("Найти…");
    expect((search as HTMLInputElement).value).toBe("");
});

test("user editor opens a focused plain input with its suggestions popover", async () => {
    render(
        <UserEmailEditor
            column={
                {
                    prop: "email",
                    model: { email: "" },
                    column: {
                        name: "Email",
                        projectKey: "raw",
                        onUserPicked: () => {},
                    },
                } as unknown as EditorType["column"]
            }
            save={() => {}}
            close={() => {}}
        />,
    );
    // The cell holds an ordinary text input, focused on open — that focus is
    // what opens the ComboBox menu (menuTrigger="focus").
    const input = await screen.findByPlaceholderText("Email или ФИО");
    await waitFor(() => expect(document.activeElement).toBe(input));
    // The list is empty until the async fetch resolves; allowsEmptyCollection
    // keeps the popover open through that first paint.
    const suggestion = await screen.findByRole("option", {
        name: "Иванов Иван (ivanov@test.local)",
    });
    expect(suggestion).toBeTruthy();
});

test("picking a user fills the bare email and never patches the display label", async () => {
    const patches: Record<string, unknown>[] = [];
    render(
        <UserEmailEditor
            column={
                {
                    prop: "email",
                    model: { email: "" },
                    column: {
                        name: "Email",
                        projectKey: "raw",
                        onUserPicked: (patch: Record<string, unknown>) => patches.push(patch),
                    },
                } as unknown as EditorType["column"]
            }
            save={() => {}}
            close={() => {}}
        />,
    );
    const input = (await screen.findByPlaceholderText("Email или ФИО")) as HTMLInputElement;
    const suggestion = await screen.findByRole("option", {
        name: "Иванов Иван (ivanov@test.local)",
    });
    fireEvent.pointerDown(suggestion);
    fireEvent.pointerUp(suggestion);
    fireEvent.click(suggestion);
    // react-aria resets the controlled input to the option's textValue after
    // the pick. That reset must be ignored: one picked-user patch, bare email.
    await new Promise((resolve) => setTimeout(resolve, 80));
    expect(patches).toEqual([
        {
            email: "ivanov@test.local",
            fullname: "Иванов Иван",
            fullnameLocked: true,
            emailCustom: false,
        },
    ]);
    expect(input.value).toBe("ivanov@test.local");
});

test("picking a user after typing applies the suggestion, not the typed text", async () => {
    const patches: Record<string, unknown>[] = [];
    render(
        <UserEmailEditor
            column={
                {
                    prop: "email",
                    model: { email: "" },
                    column: {
                        name: "Email",
                        projectKey: "raw",
                        onUserPicked: (patch: Record<string, unknown>) => patches.push(patch),
                    },
                } as unknown as EditorType["column"]
            }
            save={() => {}}
            close={() => {}}
        />,
    );
    const input = (await screen.findByPlaceholderText("Email или ФИО")) as HTMLInputElement;
    // The reported case: the operator typed part of a name/address first.
    fireEvent.change(input, { target: { value: "Иван" } });
    const suggestion = await screen.findByRole("option", {
        name: "Иванов Иван (ivanov@test.local)",
    });
    fireEvent.pointerDown(suggestion);
    fireEvent.pointerUp(suggestion);
    fireEvent.click(suggestion);
    // react-aria can still emit a change with the pre-pick query while the
    // selection commits. That is not typing and must not win over the pick.
    fireEvent.change(input, { target: { value: "Иван" } });
    await new Promise((resolve) => setTimeout(resolve, 80));
    expect(patches).toEqual([
        {
            email: "Иван",
            fullname: "",
            fullnameLocked: false,
            emailCustom: true,
        },
        {
            email: "ivanov@test.local",
            fullname: "Иванов Иван",
            fullnameLocked: true,
            emailCustom: false,
        },
    ]);
    expect(input.value).toBe("ivanov@test.local");
});

test("picking a user still saves the address when no draft callback is wired", async () => {
    const saved: unknown[] = [];
    render(
        <UserEmailEditor
            column={
                {
                    prop: "email",
                    model: { email: "" },
                    column: { name: "Email", projectKey: "raw" },
                } as unknown as EditorType["column"]
            }
            save={(value) => saved.push(value)}
            close={() => {}}
        />,
    );
    await screen.findByPlaceholderText("Email или ФИО");
    const suggestion = await screen.findByRole("option", {
        name: "Иванов Иван (ivanov@test.local)",
    });
    fireEvent.pointerDown(suggestion);
    fireEvent.pointerUp(suggestion);
    fireEvent.click(suggestion);
    await new Promise((resolve) => setTimeout(resolve, 80));
    expect(saved).toEqual(["ivanov@test.local"]);
});

test("user editor keeps the popover open while the async option list is empty", async () => {
    render(
        <UserEmailEditor
            column={
                {
                    prop: "email",
                    model: { email: "" },
                    column: { name: "Email", projectKey: "", onUserPicked: () => {} },
                } as unknown as EditorType["column"]
            }
            save={() => {}}
            close={() => {}}
        />,
    );
    // No project key → no suggestions are fetched. The popover must still
    // open (allowsEmptyCollection) and explain why the list is empty.
    expect(await screen.findByText("Пользователи не найдены")).toBeTruthy();
});

test("scrolling the picker loads the next page instead of capping at 20 users", async () => {
    render(
        <UserEmailEditor
            column={
                {
                    prop: "email",
                    model: { email: "" },
                    column: { name: "Email", projectKey: "raw", onUserPicked: () => {} },
                } as unknown as EditorType["column"]
            }
            save={() => {}}
            close={() => {}}
        />,
    );
    await screen.findByRole("option", { name: "Иванов Иван (ivanov@test.local)" });
    expect(document.querySelectorAll(".list-box-item").length).toBe(20);
    const popover = document.querySelector(".grid-user-editor__popover") as HTMLElement;
    expect(popover).toBeTruthy();
    expect(popover.closest("[data-grid-selection-keep]")).toBe(popover);
    Object.defineProperty(popover, "scrollHeight", { value: 1000, configurable: true });
    Object.defineProperty(popover, "clientHeight", { value: 100, configurable: true });
    popover.scrollTop = 900;
    fireEvent.scroll(popover);
    await waitFor(() => expect(suggestMock).toHaveBeenCalledWith("raw", "", undefined, 20, 20));
    expect(
        await screen.findByRole("option", { name: "Сотрудник 4 (more4@test.local)" }),
    ).toBeTruthy();
});
