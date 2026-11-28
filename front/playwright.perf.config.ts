import { defineConfig, devices } from "@playwright/test";

// Dedicated harness for the disposable ~94k-row fixture. It is intentionally
// outside the smoke project's testMatch/testIgnore lists: CI never runs it.
const BASE_URL = process.env.E2E_BASE_URL ?? "http://127.0.0.1:15100";

export default defineConfig({
    testDir: "./e2e/perf",
    timeout: 900_000,
    expect: { timeout: 120_000 },
    fullyParallel: false,
    workers: 1,
    reporter: [["list"]],
    use: {
        baseURL: BASE_URL,
        ignoreHTTPSErrors: true,
        trace: "off",
        screenshot: "off",
        video: "off",
        locale: "ru-RU",
        ...devices["Desktop Chrome"],
        viewport: { width: 1600, height: 1000 },
        timezoneId: "Europe/Moscow",
    },
});
