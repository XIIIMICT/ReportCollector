import { expect, test } from "bun:test";

import { renderHook } from "@testing-library/react";

import type { CollabRoom } from "../use-collab-room";
import { useRemoteCellMaps } from "../use-remote-cell-maps";

type Member = {
    userId: string;
    name: string;
    email: string;
    selection: { cellKeys: string[] } | null;
};

function room(members: Member[], locked: Map<string, { name: string; email: string }>): CollabRoom {
    return {
        me: { userId: "me" },
        members,
        lockedCells: locked,
    } as unknown as CollabRoom;
}

test("content-stabilized maps keep identity across present heartbeats", () => {
    const member: Member = {
        userId: "other",
        name: "Other",
        email: "other@example.ru",
        selection: { cellKeys: ["col_002|1"] },
    };
    const lock = { name: "Other", email: "other@example.ru" };
    const initial = room([member], new Map([["col_003|2", lock]]));
    const { result, rerender } = renderHook(({ value }) => useRemoteCellMaps(value), {
        initialProps: { value: initial },
    });
    const first = {
        locks: result.current.remoteLocks,
        presence: result.current.remotePresence,
        info: result.current.remoteCellInfo,
    };
    expect(first.locks.get("col_003|2")).toEqual({ fullname: "Other", email: "other@example.ru" });
    expect(first.presence.get("col_002|1")?.fullname).toBe("Other");
    expect(first.info.get("col_002|1")?.name).toBe("Other");

    // A heartbeat replaces the arrays/maps with equal content; the stable refs
    // must stay in the dependency lists without invalidating the memoized maps.
    const heartbeat = room(
        [{ ...member, selection: { cellKeys: ["col_002|1"] } }],
        new Map([["col_003|2", { ...lock }]]),
    );
    rerender({ value: heartbeat });
    expect(result.current.remoteLocks).toBe(first.locks);
    expect(result.current.remotePresence).toBe(first.presence);
    expect(result.current.remoteCellInfo).toBe(first.info);

    const changed = room(
        [{ ...member, selection: { cellKeys: ["col_002|3"] } }],
        new Map([["col_003|2", lock]]),
    );
    rerender({ value: changed });
    expect(result.current.remoteLocks).toBe(first.locks);
    expect(result.current.remotePresence).not.toBe(first.presence);
    expect(result.current.remoteCellInfo).not.toBe(first.info);
    expect(result.current.remoteCellInfo.has("col_002|3")).toBe(true);
});
