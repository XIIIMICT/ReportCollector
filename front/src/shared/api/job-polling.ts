/**
 * Pure polling primitive for durable export/import jobs.
 *
 * It owns only the fetch → wait → repeat loop and cancellation. Terminal
 * handling (download, toasts, local state) stays in the calling hook, so the
 * same loop can be reused by the generic table export and the renovation plan
 * export without sharing their side effects.
 */
export type JobPollResult<T> =
    | { kind: "terminal"; job: T }
    | { kind: "aborted" }
    | { kind: "error"; reason: unknown };

export async function pollJobUntilTerminal<T>(
    fetchStatus: (signal: AbortSignal) => Promise<T>,
    isTerminal: (job: T) => boolean,
    signal: AbortSignal,
    intervalMs: number,
): Promise<JobPollResult<T>> {
    for (;;) {
        if (signal.aborted) return { kind: "aborted" };
        let job: T;
        try {
            job = await fetchStatus(signal);
        } catch (reason) {
            return signal.aborted ? { kind: "aborted" } : { kind: "error", reason };
        }
        if (isTerminal(job)) return { kind: "terminal", job };
        const aborted = await new Promise<boolean>((resolve) => {
            const onAbort = () => {
                window.clearTimeout(timer);
                resolve(true);
            };
            const timer = window.setTimeout(() => {
                signal.removeEventListener("abort", onAbort);
                resolve(false);
            }, intervalMs);
            signal.addEventListener("abort", onAbort, { once: true });
        });
        if (aborted) return { kind: "aborted" };
    }
}
