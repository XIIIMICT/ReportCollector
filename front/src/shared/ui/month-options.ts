/** Russian month names with 1-based ids, lowercased as a sentence member
 * («за январь 2026», «ставка за март»). Shared by the КППК and Логистика
 * toolbar selectors — both need the same stable array identity for the grid. */
export const MONTH_OPTIONS = [
    "январь",
    "февраль",
    "март",
    "апрель",
    "май",
    "июнь",
    "июль",
    "август",
    "сентябрь",
    "октябрь",
    "ноябрь",
    "декабрь",
].map((name, index) => ({ id: String(index + 1), name }));
