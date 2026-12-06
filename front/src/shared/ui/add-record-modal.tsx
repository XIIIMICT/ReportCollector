"use client";

import {
    Button,
    ButtonGroup,
    ComboBox,
    Input,
    InputGroup,
    Label,
    ListBox,
    Modal,
    Spinner,
    Switch,
    TextField,
} from "@heroui/react";
import { Check, Plus, Xmark } from "iconoir-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { suggestProjectUsers, type UserSuggestion } from "@/shared/api/user-suggestions";
import { SmartSelect } from "@/shared/ui/smart-select";
import { errorMessage } from "@/shared/ui/text-helpers";

export type AddRecordFieldOption = {
    id: string;
    name: string;
    description?: string;
    /** Rendered in the danger color in the dropdown (the «Заблокирован» role). */
    danger?: boolean;
};

export type AddRecordField =
    | {
          kind: "text";
          key: string;
          label: string;
          placeholder?: string;
          autoComplete?: string;
      }
    | {
          kind: "boolean";
          key: string;
          label: string;
          description?: string;
      }
    | {
          kind: "select";
          key: string;
          label: string;
          placeholder?: string;
          options: AddRecordFieldOption[];
      }
    | {
          /** Email ComboBox backed by all app users of one project. */
          kind: "user";
          key: string;
          label: string;
          projectKey: string;
          placeholder?: string;
      }
    | {
          kind: "multi";
          key: string;
          label: string;
          placeholder?: string;
          options: AddRecordFieldOption[];
      };

export type AddRecordValues = Record<string, unknown>;

export type AddRecordModalProps = {
    isOpen: boolean;
    title: string;
    description?: string;
    fields: AddRecordField[];
    /** Initial field values; also used to reset the form on every open. */
    defaults: AddRecordValues;
    isPending: boolean;
    submitLabel?: string;
    /**
     * Per-field visibility predicate — evaluated against the current values.
     * This is how role-dependent forms hide fields that don't apply (e.g. the
     * responsibility block and the asset picker for a central role).
     */
    isVisible?: (field: AddRecordField, values: AddRecordValues) => boolean;
    /** Returns an error message, or null when the values are valid. */
    validate?: (values: AddRecordValues) => string | null;
    /** Throw to keep the dialog open and show the message in the form. */
    onSubmit: (values: AddRecordValues) => Promise<void>;
    onOpenChange: (open: boolean) => void;
};

export function AddRecordModal({
    isOpen,
    title,
    description,
    fields,
    defaults,
    isPending,
    submitLabel = "Добавить",
    isVisible,
    validate,
    onSubmit,
    onOpenChange,
}: AddRecordModalProps) {
    const [values, setValues] = useState<AddRecordValues>(defaults);
    const [error, setError] = useState<string | null>(null);
    const defaultsRef = useRef(defaults);
    defaultsRef.current = defaults;

    useEffect(() => {
        if (!isOpen) return;
        setValues(defaultsRef.current);
        setError(null);
    }, [isOpen]);

    const visibleFields = useMemo(
        () => (isVisible ? fields.filter((field) => isVisible(field, values)) : fields),
        [fields, isVisible, values],
    );

    function setValue(key: string, value: unknown) {
        setValues((current) => ({ ...current, [key]: value }));
    }

    async function submit() {
        const message = validate?.(values) ?? null;
        if (message) {
            setError(message);
            return;
        }
        setError(null);
        try {
            await onSubmit(values);
        } catch (reason) {
            setError(errorMessage(reason));
        }
    }

    return (
        <Modal.Backdrop
            isOpen={isOpen}
            onOpenChange={onOpenChange}
            isDismissable
            isKeyboardDismissDisabled={false}
        >
            <Modal.Container>
                <Modal.Dialog className="add-record-modal">
                    <Modal.CloseTrigger />
                    <Modal.Header className="add-record-modal__header">
                        <Plus aria-hidden="true" />
                        <Modal.Heading className="add-record-modal__title">{title}</Modal.Heading>
                    </Modal.Header>
                    <Modal.Body className="add-record-modal__body">
                        {description ? (
                            <p className="add-record-modal__hint">{description}</p>
                        ) : null}
                        {visibleFields.map((field) => (
                            <FieldControl
                                key={field.key}
                                field={field}
                                value={values[field.key]}
                                isDisabled={isPending}
                                isReadOnly={values[`${field.key}Locked`] === true}
                                onChange={(value) => setValue(field.key, value)}
                                onValuesChange={(partial) =>
                                    setValues((current) => ({ ...current, ...partial }))
                                }
                            />
                        ))}
                        {error ? (
                            <div className="form-error" role="alert">
                                {error}
                            </div>
                        ) : null}
                    </Modal.Body>
                    <Modal.Footer>
                        {/* One group for the two mutually exclusive actions —
                            the same shape as the export dialog and every other
                            confirm/cancel pair in the app. */}
                        <ButtonGroup>
                            <Button
                                variant="tertiary"
                                onPress={() => onOpenChange(false)}
                                isDisabled={isPending}
                            >
                                <Xmark aria-hidden="true" />
                                Отменить
                            </Button>
                            <Button
                                variant="primary"
                                onPress={() => void submit()}
                                isDisabled={isPending}
                            >
                                {isPending ? <Spinner color="current" size="sm" /> : <Check />}
                                {submitLabel}
                            </Button>
                        </ButtonGroup>
                    </Modal.Footer>
                </Modal.Dialog>
            </Modal.Container>
        </Modal.Backdrop>
    );
}

function FieldControl({
    field,
    value,
    isDisabled,
    isReadOnly,
    onChange,
    onValuesChange,
}: {
    field: AddRecordField;
    value: unknown;
    isDisabled: boolean;
    isReadOnly: boolean;
    onChange: (value: unknown) => void;
    onValuesChange: (partial: AddRecordValues) => void;
}) {
    if (field.kind === "boolean") {
        return (
            <Switch
                isSelected={value === true}
                isDisabled={isDisabled}
                onChange={(selected: boolean) => onChange(selected)}
            >
                <Switch.Content>
                    <Switch.Control>
                        <Switch.Thumb />
                    </Switch.Control>
                    {field.label}
                </Switch.Content>
            </Switch>
        );
    }

    if (field.kind === "user") {
        return (
            <UserEmailCombo
                field={field}
                value={typeof value === "string" ? value : ""}
                isDisabled={isDisabled}
                onChange={onChange}
                onValuesChange={onValuesChange}
            />
        );
    }

    if (field.kind === "select") {
        // The shared dropdown: ≤5 options render a plain Select, more a
        // searchable Autocomplete (hover opens either).
        return (
            <SmartSelect
                label={field.label}
                options={field.options.map((option) => ({
                    id: option.id,
                    name: option.name,
                    ...(option.description && { description: option.description }),
                    ...(option.danger && { danger: true }),
                }))}
                value={typeof value === "string" && value ? value : null}
                isDisabled={isDisabled}
                placeholder={field.placeholder ?? "Выберите значение"}
                onChange={(next) => onChange(typeof next === "string" ? next : "")}
            />
        );
    }

    if (field.kind === "multi") {
        return (
            <MultiField
                field={field}
                value={Array.isArray(value) ? (value as string[]) : []}
                isDisabled={isDisabled}
                onChange={onChange}
            />
        );
    }

    return (
        <TextField
            fullWidth
            value={typeof value === "string" ? value : ""}
            isDisabled={isDisabled}
            isReadOnly={isReadOnly}
            onChange={(next) => onChange(next)}
        >
            <Label>{field.label}</Label>
            <InputGroup fullWidth variant="secondary">
                <InputGroup.Input
                    {...(field.autoComplete && { autoComplete: field.autoComplete })}
                    {...(field.placeholder && { placeholder: field.placeholder })}
                />
            </InputGroup>
        </TextField>
    );
}

/**
 * Email picker shared by every project's add-user dialog.
 *
 * The list is loaded from `app_users` (sorted by full name, active members of
 * THIS project excluded). Options display «ФИО (email)», but `textValue` is the
 * bare email — so once the popover closes the input shows only the address.
 * `allowsCustomValue` keeps the old "type an unknown email" workflow; in that
 * case the full name stays editable and optional.
 */
function UserEmailCombo({
    field,
    value,
    isDisabled,
    onChange,
    onValuesChange,
}: {
    field: Extract<AddRecordField, { kind: "user" }>;
    value: string;
    isDisabled: boolean;
    onChange: (value: unknown) => void;
    onValuesChange: (partial: AddRecordValues) => void;
}) {
    const [inputValue, setInputValue] = useState(value);
    const [options, setOptions] = useState<UserSuggestion[]>([]);
    const [loading, setLoading] = useState(false);
    const chosenEmailRef = useRef<string | null>(null);

    useEffect(() => setInputValue(value), [value]);

    useEffect(() => {
        if (isDisabled) return;
        const controller = new AbortController();
        const timer = setTimeout(async () => {
            setLoading(true);
            try {
                setOptions(
                    await suggestProjectUsers(field.projectKey, inputValue, controller.signal),
                );
            } catch {
                if (!controller.signal.aborted) setOptions([]);
            } finally {
                if (!controller.signal.aborted) setLoading(false);
            }
        }, 180);
        return () => {
            controller.abort();
            clearTimeout(timer);
        };
    }, [field.projectKey, inputValue, isDisabled]);

    return (
        <ComboBox
            fullWidth
            variant="secondary"
            allowsCustomValue
            isDisabled={isDisabled}
            inputValue={inputValue}
            onInputChange={(next) => {
                setInputValue(next);
                if (next === chosenEmailRef.current) return;
                chosenEmailRef.current = null;
                onChange(next);
                onValuesChange({ fullname: "", fullnameLocked: false, emailCustom: true });
            }}
            onSelectionChange={(key) => {
                if (key === null) return;
                const picked = options.find((option) => option.email === String(key));
                if (!picked) return;
                chosenEmailRef.current = picked.email;
                setInputValue(picked.email);
                onChange(picked.email);
                onValuesChange({
                    email: picked.email,
                    fullname: picked.fullname,
                    fullnameLocked: true,
                    emailCustom: false,
                });
            }}
        >
            <Label>{field.label}</Label>
            <ComboBox.InputGroup>
                <Input placeholder={field.placeholder ?? "Email или ФИО"} />
                <ComboBox.Trigger />
            </ComboBox.InputGroup>
            <ComboBox.Popover>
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
                            // HeroUI filters by `textValue`, not by the rendered
                            // children. Keep BOTH parts searchable: users type
                            // either the email or the ФИО shown next to it.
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
    );
}

function MultiField({
    field,
    value,
    isDisabled,
    onChange,
}: {
    field: Extract<AddRecordField, { kind: "multi" }>;
    value: string[];
    isDisabled: boolean;
    onChange: (value: unknown) => void;
}) {
    // One shared dropdown: always a searchable Autocomplete (the field is
    // hidden for short lists) — `multiple` works either way.
    return (
        <SmartSelect
            label={field.label}
            options={field.options.map((option) => ({ id: option.id, name: option.name }))}
            value={value}
            multiple
            isDisabled={isDisabled}
            placeholder={field.placeholder ?? "Выберите значения"}
            onChange={(next) => onChange(Array.isArray(next) ? next : [])}
        />
    );
}
