"use client";

import { Button, Calendar } from "@heroui/react";
import { useRef, useState } from "react";
import { Button as AriaButton } from "react-aria-components/Button";
import { CalendarMonthPicker, CalendarYearPicker } from "react-aria-components/Calendar";

/** Shared day calendar with direct month and year navigation. */
export function PickerCalendar({ label }: { label: string }) {
    const [monthOpen, setMonthOpen] = useState(false);
    const [yearOpen, setYearOpen] = useState(false);
    const monthTriggerRef = useRef<HTMLButtonElement>(null);

    return (
        <Calendar
            aria-label={label}
            className="picker-calendar"
            data-month-open={monthOpen || undefined}
            isYearPickerOpen={yearOpen}
            onYearPickerOpenChange={(open) => {
                setYearOpen(open);
                if (open) setMonthOpen(false);
            }}
        >
            <Calendar.Header>
                <CalendarMonthPicker format="long">
                    {({ items, value, onChange }) => (
                        <>
                            <AriaButton
                                ref={monthTriggerRef}
                                className="picker-calendar__month-trigger calendar-year-picker__trigger"
                                slot={null}
                                aria-label="Выбрать месяц"
                                aria-expanded={monthOpen}
                                data-open={monthOpen || undefined}
                                onPress={() => {
                                    setYearOpen(false);
                                    setMonthOpen((open) => !open);
                                }}
                            >
                                <span className="calendar-year-picker__trigger-heading">
                                    {items.find((item) => item.id === value)?.formatted}
                                </span>
                                <span
                                    className="calendar-year-picker__trigger-indicator"
                                    aria-hidden="true"
                                >
                                    <svg
                                        aria-hidden="true"
                                        fill="none"
                                        height="1em"
                                        role="presentation"
                                        viewBox="0 0 16 16"
                                        width="1em"
                                        xmlns="http://www.w3.org/2000/svg"
                                    >
                                        <path
                                            clipRule="evenodd"
                                            d="M5.47 2.97a.75.75 0 0 1 1.06 0l4.5 4.5a.75.75 0 0 1 0 1.06l-4.5 4.5a.75.75 0 1 1-1.06-1.06L9.44 8 5.47 4.03a.75.75 0 0 1 0-1.06Z"
                                            fill="currentColor"
                                            fillRule="evenodd"
                                        />
                                    </svg>
                                </span>
                            </AriaButton>
                            <div
                                className="picker-calendar__months"
                                aria-label="Выбор месяца"
                                role="group"
                                aria-hidden={!monthOpen}
                                inert={!monthOpen}
                                data-open={monthOpen || undefined}
                                onKeyDown={(event) => {
                                    if (event.key === "Escape") {
                                        event.preventDefault();
                                        event.stopPropagation();
                                        setMonthOpen(false);
                                        monthTriggerRef.current?.focus();
                                    }
                                }}
                            >
                                {items.map((item) => (
                                    <Button
                                        key={item.id}
                                        className="calendar-year-picker__year-cell"
                                        variant="ghost"
                                        slot={null}
                                        aria-pressed={item.id === value}
                                        data-selected={item.id === value || undefined}
                                        onPress={() => {
                                            onChange(item.id);
                                            setMonthOpen(false);
                                            monthTriggerRef.current?.focus();
                                        }}
                                    >
                                        {item.formatted}
                                    </Button>
                                ))}
                            </div>
                        </>
                    )}
                </CalendarMonthPicker>
                <CalendarYearPicker>
                    {({ items, value }) => (
                        <Calendar.YearPickerTrigger aria-label="Выбрать год">
                            <Calendar.YearPickerTriggerHeading>
                                {items.find((item) => item.id === value)?.date.year}
                            </Calendar.YearPickerTriggerHeading>
                            <Calendar.YearPickerTriggerIndicator />
                        </Calendar.YearPickerTrigger>
                    )}
                </CalendarYearPicker>
                <Calendar.NavButton slot="previous" aria-label="Предыдущий месяц" />
                <Calendar.NavButton slot="next" aria-label="Следующий месяц" />
            </Calendar.Header>
            <Calendar.Grid>
                <Calendar.GridHeader>
                    {(day) => <Calendar.HeaderCell>{day}</Calendar.HeaderCell>}
                </Calendar.GridHeader>
                <Calendar.GridBody>{(date) => <Calendar.Cell date={date} />}</Calendar.GridBody>
            </Calendar.Grid>
            <Calendar.YearPickerGrid>
                <Calendar.YearPickerGridBody>
                    {({ year }) => <Calendar.YearPickerCell year={year} />}
                </Calendar.YearPickerGridBody>
            </Calendar.YearPickerGrid>
        </Calendar>
    );
}
