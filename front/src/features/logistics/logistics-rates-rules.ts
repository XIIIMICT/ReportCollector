/**
 * The «Ставки» computed rules that the grid previews while the user fills a row.
 *
 * The server is the source of truth (`back/src/logistics/rates.py`); these
 * helpers exist so the draft row can show «Направление» and the dollar cells
 * BEFORE the record exists, and they are unit-tested against the same rule.
 */

export type RateMarket = "РФ" | "БЗ" | "ДЗ";
export type RateDirection = RateMarket | "Импорт" | "Экспорт";

/** Notes are optional; zero is a filled cost. */
export function rateCostsComplete(row: Record<string, unknown>): boolean {
    return [
        "freightRateRub",
        "freightRateUsd",
        "pprRateRub",
        "pprRateUsd",
        "deliveryRateRub",
        "deliveryRateUsd",
    ].every((field) => row[field] !== null && row[field] !== undefined);
}

/**
 * Return «Направление».
 *
 * A shipment from Russia is classified by the DESTINATION market — «РФ», «БЗ»
 * or «ДЗ» (Россия → Беларусь is «БЗ», Россия → Германия is «ДЗ»). Any other
 * departure is an import when it arrives in Russia and an export otherwise.
 */
export function rateDirection(
    fromMarket: string | undefined,
    toMarket: string | undefined,
): RateDirection {
    if (fromMarket === "РФ") {
        return toMarket === "РФ" || toMarket === "БЗ" || toMarket === "ДЗ" ? toMarket : "ДЗ";
    }
    return toMarket === "РФ" ? "Импорт" : "Экспорт";
}

/** The dollar equivalent of a rub rate: RUB / the rate, two decimals. */
export function rateUsd(rub: number, usdRate: number): number {
    if (!usdRate) return 0;
    return Math.round((rub / usdRate) * 100) / 100;
}

/** The ruble equivalent of a dollar rate: USD * the rate, two decimals. */
export function rateRub(usd: number, usdRate: number): number {
    return Math.round(usd * usdRate * 100) / 100;
}

/**
 * Normalize one currency pair after an edit. Exactly one side is authoritative:
 * the one the user typed (`entered`); the other is recomputed with the current
 * rate. A null `entered` means no currency changed — the rub value wins.
 */
export function ratePair(
    rub: number | null,
    usd: number | null,
    usdRate: number,
    entered: "rub" | "usd" | null,
): { rub: number; usd: number } {
    if (entered === "usd") {
        const dollars = usd ?? 0;
        return { rub: rateRub(dollars, usdRate), usd: dollars };
    }
    const rubles = rub ?? 0;
    return { rub: rubles, usd: rateUsd(rubles, usdRate) };
}

/** «Ставка за 1 тонну», rub: the sum of the three editable rates. */
export function rateNetRub(freightRub: number, pprRub: number, deliveryRub: number): number {
    return Math.round((freightRub + pprRub + deliveryRub) * 100) / 100;
}

/** «Ставка за 1 тонну», dollars: the sum of the three computed dollars. */
export function rateNetUsd(freightUsd: number, pprUsd: number, deliveryUsd: number): number {
    return Math.round((freightUsd + pprUsd + deliveryUsd) * 100) / 100;
}

/**
 * «Направление» for the DRAFT row and the live re-derivation.
 *
 * A saved rate always carries both countries; the editable row may have
 * neither, and then the computed cell must be EMPTY rather than keep a stale
 * preview (the reported bug: fill both countries, clear them — the old value
 * stayed).
 */
export function rateDirectionPreview(
    fromId: string,
    toId: string,
    marketOf: (countryId: string) => string | undefined,
): RateDirection | "" {
    if (!fromId && !toId) return "";
    return rateDirection(marketOf(fromId), marketOf(toId));
}
