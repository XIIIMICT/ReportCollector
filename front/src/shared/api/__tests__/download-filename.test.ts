import { expect, test } from "bun:test";

import { parseContentDispositionFileName } from "../download-filename";

function responseWithDisposition(disposition: string | null): Response {
    const headers = new Headers();
    if (disposition !== null) headers.set("Content-Disposition", disposition);
    return new Response(null, { headers });
}

test("prefers the RFC 5987 UTF-8 filename and decodes it", () => {
    const response = responseWithDisposition(
        "attachment; filename=raw.xlsx; filename*=UTF-8''%D0%9F%D0%BB%D0%B0%D0%BD.xlsx",
    );
    expect(parseContentDispositionFileName(response, "fallback.xlsx")).toBe("План.xlsx");
});

test("falls back to the plain filename when there is no UTF-8 form", () => {
    const response = responseWithDisposition('attachment; filename="plan.xlsx"');
    expect(parseContentDispositionFileName(response, "fallback.xlsx")).toBe("plan.xlsx");
});

test("keeps a malformed escape verbatim instead of failing", () => {
    const response = responseWithDisposition("attachment; filename*=UTF-8''%ZZ-broken.xlsx");
    expect(parseContentDispositionFileName(response, "fallback.xlsx")).toBe("%ZZ-broken.xlsx");
});

test("uses the explicit fallback when the header is missing or empty", () => {
    expect(parseContentDispositionFileName(responseWithDisposition(null), "fallback.xlsx")).toBe(
        "fallback.xlsx",
    );
    expect(
        parseContentDispositionFileName(responseWithDisposition("attachment"), "fallback.xlsx"),
    ).toBe("fallback.xlsx");
});
