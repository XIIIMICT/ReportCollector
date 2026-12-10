"use client";

import { useCallback } from "react";

import { useRestoredState } from "@/shared/hooks/use-restored-state";

const PREFIX = "reportcollector:tree-expansion:";

export function useTreeExpansion(project: string, section: string | undefined) {
    const [states, setStates] = useRestoredState<Record<string, boolean>>({}, () => {
        try {
            const value: unknown = JSON.parse(localStorage.getItem(PREFIX + project) ?? "{}");
            return typeof value === "object" && value !== null && !Array.isArray(value)
                ? (value as Record<string, boolean>)
                : {};
        } catch {
            return {};
        }
    });
    const expanded = section ? states[section] !== false : true;
    const setExpanded = useCallback(
        (value: boolean) => {
            if (!section) return;
            setStates((current) => {
                const next = { ...current, [section]: value };
                try {
                    localStorage.setItem(PREFIX + project, JSON.stringify(next));
                } catch {
                    /* Storage is optional. */
                }
                return next;
            });
        },
        [project, section, setStates],
    );
    return [expanded, setExpanded] as const;
}
