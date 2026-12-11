import { afterEach, expect, test } from "bun:test";

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { I18nProvider } from "react-aria-components";

import { DateTimePicker } from "../date-time-picker";
import { PickerCalendar } from "../picker-calendar";

afterEach(cleanup);

test("header shows only the year and shares HeroUI trigger styling across picker states", () => {
    render(
        <I18nProvider locale="ru-RU">
            <DateTimePicker
                ariaLabel="Дата"
                kind="date"
                value={Date.UTC(2026, 4, 15, 12)}
                onChange={() => {}}
            />
        </I18nProvider>,
    );
    fireEvent.click(document.querySelector('[data-slot="date-picker-trigger"]')!);

    const month = screen.getByRole("button", { name: "Выбрать месяц" });
    const year = screen.getByRole("button", { name: "Выбрать год" });
    expect(year.textContent).toBe("2026");
    expect(month.classList.contains("calendar-year-picker__trigger")).toBe(true);
    expect(month.querySelector(".calendar-year-picker__trigger-heading")).toBeTruthy();
    expect(month.querySelector(".calendar-year-picker__trigger-indicator svg")?.outerHTML).toBe(
        year.querySelector(".calendar-year-picker__trigger-indicator svg")?.outerHTML,
    );
    expect(month.getAttribute("data-open")).toBeNull();
    const months = document.querySelector(".picker-calendar__months");
    expect(months?.getAttribute("aria-hidden")).toBe("true");
    expect(months?.hasAttribute("inert")).toBe(true);
    fireEvent.click(month);
    expect(month.getAttribute("aria-expanded")).toBe("true");
    expect(month.getAttribute("data-open")).toBe("true");
    expect(months?.getAttribute("aria-hidden")).toBe("false");
    expect(months?.hasAttribute("inert")).toBe(false);
    fireEvent.click(year);
    expect(month.getAttribute("aria-expanded")).toBe("false");
    expect(month.getAttribute("data-open")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "2025" }));
    expect(year.textContent).toBe("2025");
});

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
