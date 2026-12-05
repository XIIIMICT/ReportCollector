import { expect, mock, test } from "bun:test";

import { renderHook } from "@testing-library/react";

const setThemeMock = mock(() => {});

mock.module("next-themes", () => ({
    useTheme: () => ({ setTheme: setThemeMock }),
}));

const { useApplySavedThemeOnMount } = await import("../use-apply-saved-theme");

test("applies the theme captured at mount exactly once", () => {
    setThemeMock.mockClear();
    const { rerender } = renderHook(({ theme }) => useApplySavedThemeOnMount(theme), {
        initialProps: { theme: "dark" },
    });
    expect(setThemeMock).toHaveBeenCalledTimes(1);
    expect(setThemeMock).toHaveBeenCalledWith("dark");

    rerender({ theme: "light" });
    expect(setThemeMock).toHaveBeenCalledTimes(1);
});

test("does not reset a later user choice when setTheme identity changes", () => {
    setThemeMock.mockClear();
    const { rerender } = renderHook(({ theme }) => useApplySavedThemeOnMount(theme), {
        initialProps: { theme: "system" },
    });
    expect(setThemeMock).toHaveBeenCalledWith("system");

    setThemeMock.mockClear();
    rerender({ theme: "light" });
    expect(setThemeMock).not.toHaveBeenCalled();
});
