"use client";

import { Button, Calendar } from "@heroui/react";
import { NavArrowRight } from "iconoir-react";
import { useRef, useState } from "react";
import { CalendarMonthPicker } from "react-aria-components/Calendar";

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
                            <Button
                                ref={monthTriggerRef}
                                className="picker-calendar__month-trigger"
                                variant="ghost"
                                slot={null}
                                aria-label="Выбрать месяц"
                                aria-expanded={monthOpen}
                                onPress={() => {
                                    setYearOpen(false);
                                    setMonthOpen((open) => !open);
                                }}
                            >
                                {items.find((item) => item.id === value)?.formatted}
                                <NavArrowRight aria-hidden="true" />
                            </Button>
                            {monthOpen ? (
                                <div
                                    className="picker-calendar__months"
                                    aria-label="Выбор месяца"
                                    role="group"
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
                            ) : null}
                        </>
                    )}
                </CalendarMonthPicker>
                <Calendar.YearPickerTrigger aria-label="Выбрать год">
                    <Calendar.YearPickerTriggerHeading format={{ year: "numeric" }} />
                    <Calendar.YearPickerTriggerIndicator />
                </Calendar.YearPickerTrigger>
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
