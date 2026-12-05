import { useTheme } from "next-themes";
import { useEffect, useRef } from "react";

/**
 * Apply the user's saved theme once when a workspace mounts.
 *
 * `next-themes` changes the identity of `setTheme` on every theme switch, so
 * the effect must not depend on it — otherwise switching theme in the profile
 * dialog would immediately reset it to the value captured at mount. Capturing
 * both values in refs gives mount-only behaviour without suppressing the
 * dependency rule. Previously each workspace repeated this contract inline.
 */
export function useApplySavedThemeOnMount(savedTheme: string): void {
    const { setTheme } = useTheme();
    const savedThemeAtMountRef = useRef(savedTheme);
    const setThemeAtMountRef = useRef(setTheme);
    useEffect(() => {
        setThemeAtMountRef.current(savedThemeAtMountRef.current);
    }, []);
}
