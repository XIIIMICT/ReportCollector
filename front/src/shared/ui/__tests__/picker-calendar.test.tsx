import { afterEach, expect, test } from "bun:test";

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { I18nProvider } from "react-aria-components";

import { DateTimePicker } from "../date-time-picker";
import { PickerCalendar } from "../picker-calendar";

afterEach(cleanup);

test("month and year navigation do not select a day", () => {
    render(
        <I18nProvider locale="ru-RU">
            <PickerCalendar label="Выбор даты" />
        </I18nProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Выбрать месяц" }));
    expect(screen.getByRole("group", { name: "Выбор месяца" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "февраль" }));
    expect(screen.queryByRole("group", { name: "Выбор месяца" })).toBeNull();
    expect(screen.getByRole("button", { name: "Выбрать месяц" }).textContent).toContain("февраль");
    fireEvent.click(screen.getByRole("button", { name: "Выбрать год" }));
    expect(screen.getByRole("button", { name: "Выбрать год" }).getAttribute("aria-expanded")).toBe(
        "true",
    );
});

test("switching calendar month does not change the date field", () => {
    let changes = 0;
    const view = render(
        <I18nProvider locale="ru-RU">
            <DateTimePicker
                ariaLabel="Дата"
                kind="date"
                value={Date.UTC(2026, 4, 15, 12)}
                onChange={() => {
                    changes += 1;
                }}
            />
        </I18nProvider>,
    );
    const trigger = view.container.querySelector('[data-slot="date-picker-trigger"]');
    expect(trigger).not.toBeNull();
    fireEvent.click(trigger!);
    fireEvent.click(screen.getByRole("button", { name: "Выбрать месяц" }));
    fireEvent.click(screen.getByRole("button", { name: "февраль" }));
    expect(changes).toBe(0);
    fireEvent.click(screen.getByRole("button", { name: "Выбрать год" }));
    fireEvent.click(screen.getByRole("button", { name: "2025" }));
    expect(changes).toBe(0);
});
