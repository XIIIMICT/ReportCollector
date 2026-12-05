/**
 * Extract the file name from an HTTP `Content-Disposition` header.
 *
 * The plan name is Cyrillic, so the RFC 5987 `filename*` form is preferred: the
 * bare `filename` only carries a percent-encoded copy the browser would save
 * raw. A malformed escape is kept as-is rather than failing the download.
 */
export function parseContentDispositionFileName(response: Response, fallback: string): string {
    const disposition = response.headers.get("Content-Disposition") ?? "";
    const star = /filename\*\s*=UTF-8''([^;]+)/i.exec(disposition);
    const plain = /filename="?([^";]+)"?/.exec(disposition);
    if (star?.[1]) {
        try {
            return decodeURIComponent(star[1]);
        } catch {
            return star[1];
        }
    }
    return plain?.[1] || fallback;
}
