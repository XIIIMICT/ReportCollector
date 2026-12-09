/** The plan's nullable-boolean click cycle: пусто → Да → Нет → пусто. */
export function nextRenovationBoolean(
    current: boolean | null,
    allowsNull: boolean,
): boolean | null {
    return allowsNull
        ? current === true
            ? false
            : current === false
              ? null
              : true
        : current !== true;
}
