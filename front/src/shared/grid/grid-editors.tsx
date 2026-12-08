import { Calendar, ComboBox, DatePicker, Input, ListBox } from "@heroui/react";
import { CalendarDate, parseDate } from "@internationalized/date";
import type { EditorType } from "@revolist/react-datagrid";
import { useEffect, useMemo, useRef, useState } from "react";

import { suggestProjectUsers, type UserSuggestion } from "@/shared/api/user-suggestions";
import { SmartSelect } from "@/shared/ui/smart-select";

type SelectOption = {
    value: string;
    label: string;
    /** Rendered in the danger color (the «Заблокирован» role). */
    danger?: boolean;
}; /** Wrap an in-cell editor: stops the grid's pointer/keyboard handling and closes on Escape. */
function EditorShell({ children, close }: { children: React.ReactNode; close: () => void }) {
    const rootRef = useRef<HTMLDivElement>(null);
    return (
        <div
            ref={rootRef}
            className="grid-autocomplete-editor"
            onPointerDown={(event) => event.stopPropagation()}
            onKeyDown={(event) => {
                event.stopPropagation();
                if (event.key === "Escape") close();
            }}
        >
            {children}
        </div>
    );
}

export function SelectEditor({
    column,
    save,
    close,
    val,
    handoff,
}: EditorType & { handoff?: boolean }) {
    const optionsForRow = (
        column.column as {
            optionsForRow?: (row: Record<string, unknown>) => SelectOption[];
        }
    ).optionsForRow;
    const options = useMemo(() => {
        const dynamic = optionsForRow?.(column.model);
        if (dynamic) return dynamic;
        return Array.isArray(column.column.source) ? (column.column.source as SelectOption[]) : [];
    }, [column.column.source, column.model, optionsForRow]);
    const current = String(column.value ?? column.model[String(column.prop)] ?? "");
    // A handoff opens the editor with an empty, focused search field: the text
    // just committed in the previous cell belongs to that cell, not here.
    const typed = handoff ? undefined : typedSeed(val, column);

    return (
        <EditorShell close={close}>
            <SmartSelect
                ariaLabel={String(column.column.name)}
                placeholder="Выберите значение"
                options={options.map((option) => ({
                    id: option.value,
                    name: option.label,
                    ...(option.danger && { danger: true }),
                }))}
                value={current || null}
                onChange={(value) => save(typeof value === "string" ? value : "")}
                embedded
                onDismiss={close}
                forceSearchable={handoff === true}
                initialQuery={typed}
            />
        </EditorShell>
    );
}

export function MultiAssetEditor({ column, save, close }: EditorType) {
    const options = useMemo(
        () => normalizeStringArray(column.column.source),
        [column.column.source],
    );
    const [selected, setSelected] = useState<string[]>(() =>
        normalizeStringArray(column.value ?? column.model[String(column.prop)]),
    );
    const initial = useRef(selected);
    // The set is saved as a whole: «Применить» is live only when it changed.
    const changed =
        selected.length !== initial.current.length ||
        selected.some((option, index) => option !== initial.current[index]);

    return (
        <EditorShell close={close}>
            <SmartSelect
                ariaLabel="Активы"
                placeholder="Выберите активы"
                options={options.map((option) => ({ id: option, name: option }))}
                value={selected}
                multiple
                onChange={(value) => setSelected(Array.isArray(value) ? value : [])}
                embedded
                onDismiss={close}
                // A multi-select commits the whole set: the shared action bar
                // reports it, as it does in the column filter.
                confirmEnabled={changed}
                onCancel={close}
                onConfirm={() => save(options.filter((option) => selected.includes(option)))}
            />
        </EditorShell>
    );
}

/**
 * Email editor of the users' placeholder row.
 *
 * The cell itself is a plain text Input; the ComboBox's suggestions popover
 * opens on mount — i.e. on the double click that opened the cell. `autoFocus`
 * gives the input focus (the `focus` menu trigger), and `allowsEmptyCollection`
 * is essential: the options are fetched asynchronously, so the collection is
 * empty on the first paint and react-aria would otherwise keep the popover shut.
 *
 * Typing a custom email patches the whole draft atomically through
 * `onUserPicked`; picking an existing user patches email, ФИО and the lock flags
 * together, because `save` carries only one cell's value. In both cases creation
 * is triggered by the owner's placeholder commit.
 */
export function UserEmailEditor({ column, save, close }: EditorType) {
    const projectKey = String((column.column as { projectKey?: string }).projectKey ?? "");
    const onUserPicked = (
        column.column as {
            onUserPicked?: (patch: Record<string, unknown>) => void;
        }
    ).onUserPicked;
    const initial = String(column.value ?? column.model[String(column.prop)] ?? "");
    const [inputValue, setInputValue] = useState(initial);
    const [options, setOptions] = useState<UserSuggestion[]>([]);
    const [loading, setLoading] = useState(false);
    const chosenEmailRef = useRef<string | null>(null);
    const chosenLabelRef = useRef<string | null>(null);

    useEffect(() => {
        if (!projectKey) return;
        const controller = new AbortController();
        const timer = window.setTimeout(() => {
            void (async () => {
                setLoading(true);
                try {
                    setOptions(
                        await suggestProjectUsers(projectKey, inputValue, controller.signal),
                    );
                } catch {
                    if (!controller.signal.aborted) setOptions([]);
                } finally {
                    if (!controller.signal.aborted) setLoading(false);
                }
            })();
        }, 180);
        return () => {
            controller.abort();
            window.clearTimeout(timer);
        };
    }, [projectKey, inputValue]);

    return (
        <EditorShell close={close}>
            <ComboBox
                aria-label={String(column.column.name ?? "Email")}
                autoFocus
                fullWidth
                allowsCustomValue
                allowsEmptyCollection
                menuTrigger="focus"
                inputValue={inputValue}
                onInputChange={(next) => {
                    // react-aria resets a CONTROLLED input to the picked item's
                    // `textValue` («ФИО (email)») right after `onSelectionChange`.
                    // That reset is not typing: ignoring it keeps the bare
                    // address in the cell and prevents a second patch from
                    // replacing it with an invalid email (which killed creation).
                    if (next === chosenEmailRef.current || next === chosenLabelRef.current) {
                        return;
                    }
                    setInputValue(next);
                    chosenEmailRef.current = null;
                    chosenLabelRef.current = null;
                    // Typing a custom email is ONE atomic draft patch: address
                    // + the flags that keep ФИО optional/editable. Doing it in a
                    // single patch (instead of `save` + a second patch) avoids
                    // two concurrent commits racing into two creations.
                    if (onUserPicked) {
                        onUserPicked({
                            email: next,
                            // A previously picked suggestion's name must not
                            // leak into a now-custom address.
                            fullname: "",
                            emailCustom: true,
                            fullnameLocked: false,
                        });
                    } else {
                        save(next);
                    }
                }}
                onSelectionChange={(key) => {
                    if (key === null) return;
                    const picked = options.find((option) => option.email === String(key));
                    if (!picked) return;
                    chosenEmailRef.current = picked.email;
                    chosenLabelRef.current = picked.fullname
                        ? `${picked.fullname} (${picked.email})`
                        : picked.email;
                    setInputValue(picked.email);
                    onUserPicked?.({
                        email: picked.email,
                        fullname: picked.fullname,
                        fullnameLocked: true,
                        emailCustom: false,
                    });
                }}
                className="grid-user-editor"
            >
                <ComboBox.InputGroup className="grid-user-editor__group">
                    <Input
                        aria-label={String(column.column.name ?? "Email")}
                        placeholder="Email или ФИО"
                        className="grid-user-editor__input"
                    />
                    <ComboBox.Trigger className="grid-user-editor__trigger" />
                </ComboBox.InputGroup>
                <ComboBox.Popover className="grid-user-editor__popover">
                    <ListBox
                        renderEmptyState={() => (
                            <div className="text-muted p-3 text-sm">
                                {loading ? "Поиск…" : "Пользователи не найдены"}
                            </div>
                        )}
                    >
                        {options.map((option) => (
                            <ListBox.Item
                                key={option.email}
                                id={option.email}
                                textValue={
                                    option.fullname
                                        ? `${option.fullname} (${option.email})`
                                        : option.email
                                }
                            >
                                {option.fullname
                                    ? `${option.fullname} (${option.email})`
                                    : option.email}
                            </ListBox.Item>
                        ))}
                    </ListBox>
                </ComboBox.Popover>
            </ComboBox>
        </EditorShell>
    );
}

export function ReferenceEditor({
    column,
    save,
    close,
    val,
    handoff,
}: EditorType & { handoff?: boolean }) {
    const values = useMemo(
        () => normalizeStringArray(column.column.source),
        [column.column.source],
    );
    const allowsEmpty = values.includes("");
    const options = values.filter(Boolean);
    const current = String(column.value ?? column.model[String(column.prop)] ?? "");
    // No seed on a handoff: the previous cell's committed text must never
    // become this dictionary cell's search query.
    const typed = handoff ? undefined : typedSeed(val, column);

    return (
        <EditorShell close={close}>
            <SmartSelect
                ariaLabel="Справочное значение"
                placeholder="Выберите значение"
                options={options.map((option) => ({ id: option, name: option }))}
                value={current || null}
                onChange={(value) => save(typeof value === "string" ? value : "")}
                embedded
                onDismiss={close}
                nullOption={{ label: "Не задан", present: allowsEmpty }}
                emptyMessage="При текущих вводных для этого поля нет допустимых значений"
                forceSearchable={handoff === true}
                initialQuery={typed}
            />
        </EditorShell>
    );
}

/**
 * Date editor for plain-date cells (value is an ISO `YYYY-MM-DD` string or
 * null/empty). Opens a HeroUI DatePicker on the same dblclick path as the
 * reference/select editors; picking (or clearing) commits the chosen value
 * by saving the ISO string and closing the editor.
 */
export function DateEditor({ column, save, close }: EditorType) {
    const rootRef = useRef<HTMLDivElement>(null);
    const [value, setValue] = useState<CalendarDate | null>(() =>
        parseDateCellValue(column.value ?? column.model[String(column.prop)]),
    );

    return (
        <div
            ref={rootRef}
            className="grid-autocomplete-editor"
            onPointerDown={(event) => event.stopPropagation()}
            onKeyDown={(event) => {
                event.stopPropagation();
                if (event.key === "Escape") close();
            }}
        >
            <DatePicker
                aria-label={String(column.column.name)}
                value={value}
                onChange={(next) => {
                    setValue(next);
                    // The picker clears the value when the user deletes the
                    // field; a selected date serializes to `YYYY-MM-DD`.
                    save(next === null ? "" : next.toString());
                    close();
                }}
                granularity="day"
                shouldCloseOnSelect
                defaultOpen
                hideTimeZone
            >
                <DatePicker.Trigger className="grid-autocomplete-editor__hidden-trigger" />
                <DatePicker.Popover
                    className="grid-date-editor__popover"
                    // HeroUI's DatePicker.Popover does not wire a triggerRef to the
                    // react-aria Popover (unlike Autocomplete), so the calendar
                    // would float to the viewport's top-left. Anchor it explicitly
                    // to the editor wrapper (which fills the cell).
                    triggerRef={rootRef}
                >
                    <Calendar>
                        <Calendar.Header>
                            <Calendar.Heading />
                            <Calendar.NavButton slot="previous" aria-label="Предыдущий месяц">
                                ‹
                            </Calendar.NavButton>
                            <Calendar.NavButton slot="next" aria-label="Следующий месяц">
                                ›
                            </Calendar.NavButton>
                        </Calendar.Header>
                        <Calendar.Grid>
                            <Calendar.GridHeader>
                                {(day) => <Calendar.HeaderCell>{day}</Calendar.HeaderCell>}
                            </Calendar.GridHeader>
                            <Calendar.GridBody>
                                {(date) => <Calendar.Cell date={date} />}
                            </Calendar.GridBody>
                        </Calendar.Grid>
                    </Calendar>
                </DatePicker.Popover>
            </DatePicker>
        </div>
    );
}

/** Parse an ISO `YYYY-MM-DD` (or empty/null) cell value into a CalendarDate. */
function parseDateCellValue(value: unknown): CalendarDate | null {
    if (typeof value !== "string" || value.trim() === "") return null;
    try {
        return parseDate(value.trim().slice(0, 10));
    } catch {
        return null;
    }
}

/**
 * The printable character that opened a select editor from a selected cell.
 *
 * RevoGrid's `renderEditor()` passes `editCell.val` to the editor, but when no
 * key was typed it substitutes the cell's CURRENT stored value for `val`
 * (`getSaveData()` falls back to `getCellData(data.value)`). For a dictionary
 * cell that stored value is a UUID — passing it to `SmartSelect.initialQuery`
 * would put the raw UUID in the search field, which must never be visible.
 *
 * A genuine typed seed is a single string that differs from the stored value.
 */
function typedSeed(val: unknown, column: EditorType["column"]): string | undefined {
    if (typeof val !== "string" || val.length === 0) return undefined;
    const stored = column.value ?? column.model[String(column.prop)];
    if (val === stored || val === String(stored ?? "")) return undefined;
    return val;
}

function normalizeStringArray(value: unknown): string[] {
    if (!Array.isArray(value)) return [];
    return value
        .filter((item): item is string => typeof item === "string")
        .map((item) => item.trim());
}
