import { expect, mock, test } from "bun:test";

import { pollJobUntilTerminal } from "../job-polling";

const done = (status: string) => ({ status });

test("polls until a terminal job is observed", async () => {
    let calls = 0;
    const fetchStatus = mock(async () => done(++calls === 1 ? "pending" : "done"));

    const result = await pollJobUntilTerminal(
        fetchStatus,
        (job) => job.status === "done",
        new AbortController().signal,
        0,
    );
    expect(result.kind).toBe("terminal");
    expect(fetchStatus).toHaveBeenCalledTimes(2);
});

test("an aborted signal stops polling without an error", async () => {
    const controller = new AbortController();
    const fetchStatus = mock(async () => done("pending"));
    const polling = pollJobUntilTerminal(fetchStatus, () => false, controller.signal, 10_000);
    // Let the first fetch settle, then abort while waiting for the next poll.
    await Promise.resolve();
    await Promise.resolve();
    controller.abort();
    expect(await polling).toEqual({ kind: "aborted" });
    expect(fetchStatus).toHaveBeenCalledTimes(1);
});

test("a fetch rejection becomes an error result", async () => {
    const reason = new Error("network");
    const result = await pollJobUntilTerminal(
        async () => {
            throw reason;
        },
        () => true,
        new AbortController().signal,
        0,
    );
    expect(result).toEqual({ kind: "error", reason });
});
