export type CollabUser = {
    userId: string;
    name: string;
    email: string;
    sessionId: string;
};

export type CollabMember = CollabUser & {
    selection?: Record<string, unknown> | null;
    /** Assets the member has access to (for presence scoping). */
    assets?: string[];
    /** The member's role in the project (admin or asset_worker). */
    role?: string;
};

export type CollabStatus = "offline" | "connecting" | "online";

export type CollabCloseDetails = {
    code: number;
    reason: string;
    wasClean: boolean;
};

export type CollabCellChanged = {
    section: string;
    reportMonth: string | null;
    scope?: string | null;
    rowId: string;
    field: string;
    value: unknown;
    revision: number;
    actionId: number;
    user: { userId: string; name: string; email: string };
    at: string;
};

export type CollabRowsChanged = {
    section: string;
    reportMonth: string | null;
    user: { userId: string; name: string; email: string };
    at: string;
};

export type CollabHandlers = {
    /** The connection was restored; refetch authoritative data after the gap. */
    onReconnect?: () => void;
    onHello?: (me: CollabUser, members: CollabMember[]) => void;
    onMembers?: (members: CollabMember[]) => void;
    onCellLocked?: (key: string, user: CollabUser) => void;
    onCellUnlocked?: (key: string, user: CollabUser) => void;
    onCellChanged?: (event: CollabCellChanged) => void;
    /** The plan row set changed (add/delete/submit/approve) — refetch the data. */
    onRowsChanged?: (event: CollabRowsChanged) => void;
    onConnectionChange?: (status: CollabStatus) => void;
    /** Close code from the browser, for diagnosing handshake vs relay failures. */
    onConnectionClose?: (details: CollabCloseDetails) => void;
    onLeaseDenied?: (keys: string[], user: CollabUser) => void;
    /**
     * Another tab of the same account took over the user's selection
     * (the backend keeps one presence entry per user). The local selection
     * must be cleared silently — the server entry already belongs to the
     * other tab.
     */
    onSelectionPreempted?: () => void;
};

/**
 * Whether two presence selections are identical. The backend stores the
 * selection object as sent ({label, cellKeys}), so a plain compare of the
 * label plus the cell keys is enough to tell our own echo from another
 * tab's takeover.
 */
function sameSelection(
    a: Record<string, unknown> | null | undefined,
    b: Record<string, unknown> | null | undefined,
): boolean {
    if (a === b) return true;
    if (!a || !b) return false;
    if (a.label !== b.label) return false;
    const aKeys = Array.isArray(a.cellKeys) ? (a.cellKeys as unknown[]) : [];
    const bKeys = Array.isArray(b.cellKeys) ? (b.cellKeys as unknown[]) : [];
    return aKeys.length === bKeys.length && aKeys.every((key, index) => key === bKeys[index]);
}

const HEARTBEAT_INTERVAL_MS = 15000;
const LEASE_RENEW_INTERVAL_MS = 10000;
const RECONNECT_BASE_DELAY_MS = 1000;
const RECONNECT_MAX_DELAY_MS = 16000;
// How much inactivity (mouse/keyboard/hidden tab) is allowed before the
// member is considered gone: leases are released immediately, presence fades
// by the server TTL (25s). You can't "block" a cell just by walking away:
// without renewal the lease expires in 20s.
const IDLE_TIMEOUT_MS = 120000;

// One browser session = one page load: the session id is created once per
// page and shared by the WebSocket (room presence) and the REST edit calls
// (undo/redo scoping). A page reload gets a fresh id, so undo/redo history
// never survives a reload.
let pageSessionId: string | null = null;

export function getCollabSessionId(): string {
    pageSessionId ??= crypto.randomUUID();
    return pageSessionId;
}

/**
 * The backend returns room members as a map {userId: member},
 * the client works with a list — normalize at the protocol boundary.
 */
function normalizeMember(member: CollabMember): CollabMember {
    return {
        ...member,
        assets: Array.isArray(member.assets)
            ? member.assets.filter((asset): asset is string => typeof asset === "string")
            : [],
    };
}

function toMembers(raw: unknown): CollabMember[] {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return [];
    return Object.values(raw as Record<string, CollabMember>)
        .filter((member): member is CollabMember => Boolean(member) && typeof member === "object")
        .map(normalizeMember);
}

/** Backend WS endpoints: routed by project key. */
const COLLAB_WS_PATHS: Record<string, string> = {
    raw_materials: "/api/ws/raw-materials",
    renovation: "/api/ws/renovation",
    kppk: "/api/ws/kppk",
    logistics: "/api/ws/logistics",
    mappings: "/api/ws/mappings",
};
const DEFAULT_COLLAB_WS_PATH = "/api/ws/raw-materials";

const LOOPBACK_HOSTS = new Set(["localhost", "127.0.0.1", "::1", "[::1]"]);

/**
 * Where the browser should open the collaboration socket.
 *
 * An empty `COLLAB_WS_PUBLIC_URL` means "same origin", with nginx terminating
 * TLS and proxying `/api/ws/` to the backend. A configured loopback address is
 * only valid when the PAGE itself is loopback: a stale dev value copied into a
 * production `.env` would otherwise send every remote user to their own
 * localhost:8000, where nothing listens — collaboration then dies on every
 * project while REST keeps working, which is exceptionally hard to diagnose.
 */
export function resolveCollabWsUrl(
    configured: string | undefined,
    path: string,
    pageHost: string,
    pageProtocol: string,
): string {
    const protocol = pageProtocol === "https:" ? "wss:" : "ws:";
    const sameOrigin = `${protocol}//${pageHost}${path}`;
    const raw = configured?.trim();
    if (!raw) return sameOrigin;
    try {
        const url = new URL(raw);
        const configuredLoopback = LOOPBACK_HOSTS.has(url.hostname);
        const pageLoopback = LOOPBACK_HOSTS.has(pageHost.split(":")[0] ?? "");
        if (configuredLoopback && !pageLoopback) return sameOrigin;
        return raw;
    } catch {
        return sameOrigin;
    }
}

/** Return the WS endpoint path for the given project key. */
export function collabWsPath(projectKey: string): string {
    return COLLAB_WS_PATHS[projectKey] ?? DEFAULT_COLLAB_WS_PATH;
}

export class CollabWsClient {
    private readonly sessionId = getCollabSessionId();
    private readonly clientId = crypto.randomUUID();
    private socket: WebSocket | null = null;
    private reconnectAttempt = 0;
    private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    private heartbeatTimer: ReturnType<typeof setInterval> | null = null;
    private renewTimer: ReturnType<typeof setInterval> | null = null;
    private ownedLeases = new Set<string>();
    private closed = false;
    /** The moment of the user's last activity (mouse, keyboard, focus). */
    private lastActivityAt = Date.now();
    /** Whether the member is away: inactivity > IDLE_TIMEOUT_MS or a hidden tab. */
    private away = false;
    private lastSelection: Record<string, unknown> | null = null;
    private meUserId: string | null = null;
    private receivedHello = false;
    /** Authoritative local view used to merge delta presence frames. */
    private members = new Map<string, CollabMember>();
    /** Highest sequenced presence frame applied on this socket. */
    private presenceSeq = 0;
    private readonly activityDetach: Array<() => void> = [];

    constructor(
        private readonly room: {
            projectKey: string;
            section: string;
            reportMonth: string | null;
            scope?: string | null;
        },
        private readonly handlers: CollabHandlers,
    ) {}

    connect(): void {
        this.closed = false;
        this.attachActivityListeners();
        void this.open();
    }

    disconnect(): void {
        this.closed = true;
        this.clearTimers();
        this.detachActivityListeners();
        this.ownedLeases.clear();
        this.socket?.close();
        this.socket = null;
    }

    acquireLeases(keys: string[]): void {
        this.send({ type: "lease:acquire", cells: keys });
    }

    releaseLeases(keys: string[]): void {
        const owned = keys.filter((key) => this.ownedLeases.has(key));
        if (!owned.length) return;
        this.send({ type: "lease:release", cells: owned });
        for (const key of owned) this.ownedLeases.delete(key);
    }

    setSelection(selection: Record<string, unknown> | null): void {
        this.lastSelection = selection;
        this.send({ type: "presence", selection });
    }

    private async open(): Promise<void> {
        this.handlers.onConnectionChange?.("connecting");
        try {
            const ticketParams = new URLSearchParams({ project: this.room.projectKey });
            if (this.room.scope) ticketParams.set("scope", this.room.scope);
            const ticketPath = `/api/collab/ticket?${ticketParams}`;
            const response = await fetch(ticketPath, { cache: "no-store" });
            if (!response.ok) {
                throw new Error(`Тикет не получен: ${response.status}.`);
            }
            const payload = (await response.json()) as { ticket: string; wsUrl?: string };
            if (this.closed) return;
            const query = new URLSearchParams({
                project: this.room.projectKey,
                section: this.room.section,
                reportMonth: this.room.reportMonth ?? "",
                scope: this.room.scope ?? "",
                clientId: this.clientId,
                sessionId: this.sessionId,
                ticket: payload.ticket,
            });
            const wsPath = COLLAB_WS_PATHS[this.room.projectKey] ?? DEFAULT_COLLAB_WS_PATH;
            const baseUrl = resolveCollabWsUrl(
                payload.wsUrl,
                wsPath,
                window.location.host,
                window.location.protocol,
            );
            const socket = new WebSocket(`${baseUrl}?${query}`);
            this.socket = socket;
            socket.onopen = () => {
                this.reconnectAttempt = 0;
                this.handlers.onConnectionChange?.("online");
                this.startHeartbeat();
                this.startLeaseRenewal();
            };
            socket.onmessage = (event) => this.handleMessage(event.data);
            socket.onclose = (event) => {
                this.handlers.onConnectionClose?.({
                    code: event.code,
                    reason: event.reason,
                    wasClean: event.wasClean,
                });
                this.handleClose();
            };
            socket.onerror = () => socket.close();
        } catch {
            this.scheduleReconnect();
        }
    }

    private handleMessage(raw: unknown): void {
        let message: Record<string, unknown>;
        try {
            message = JSON.parse(String(raw)) as Record<string, unknown>;
        } catch {
            return;
        }
        if (!message || typeof message !== "object") return;
        switch (message.type) {
            case "hello": {
                if (this.receivedHello) this.handlers.onReconnect?.();
                this.receivedHello = true;
                this.meUserId = (message.user as CollabUser | undefined)?.userId ?? null;
                // A hello is the authoritative reconnect resync: replace the
                // local view and reset the sequence. The socket is new, so no
                // older delta can still be in flight for this connection.
                const members = toMembers(message.members);
                this.members = new Map(
                    members.map((member) => [String(member.userId ?? ""), member]),
                );
                this.presenceSeq = 0;
                this.handlers.onHello?.(message.user as CollabUser, members);
                break;
            }
            case "presence:update": {
                const seq = typeof message.seq === "number" ? message.seq : 0;
                // Deltas are absolute per member, but dropped/reordered frames
                // are still possible (two workers publish independently).
                // Only a strictly newer frame may change the local view.
                if (seq > 0 && seq <= this.presenceSeq) break;
                if (seq > 0) this.presenceSeq = seq;
                const changes = message.changes;
                if (Array.isArray(changes)) {
                    let changed = false;
                    for (const change of changes) {
                        if (!change || typeof change !== "object") continue;
                        const member = change.member;
                        const userId = String(
                            (member &&
                                typeof member === "object" &&
                                (member as CollabMember).userId) ||
                                change.userId ||
                                "",
                        );
                        if (!userId) continue;
                        if (member === null) {
                            changed = this.members.delete(userId) || changed;
                        } else if (member && typeof member === "object") {
                            this.members.set(userId, normalizeMember(member as CollabMember));
                            changed = true;
                        }
                    }
                    if (!changed) break;
                } else {
                    this.members = new Map(
                        toMembers(message.members).map((member) => [
                            String(member.userId ?? ""),
                            member,
                        ]),
                    );
                }
                this.applyMembers([...this.members.values()]);
                break;
            }
            case "cell:locked":
                this.handlers.onCellLocked?.(String(message.key), message.user as CollabUser);
                break;
            case "cell:unlocked":
                this.handlers.onCellUnlocked?.(String(message.key), message.user as CollabUser);
                break;
            case "cell:changed":
                this.handlers.onCellChanged?.(message as unknown as CollabCellChanged);
                break;
            case "rows:changed":
                this.handlers.onRowsChanged?.(message as unknown as CollabRowsChanged);
                break;
            case "lease:granted":
                for (const key of (message.cells as string[]) ?? []) {
                    this.ownedLeases.add(key);
                }
                break;
            case "lease:denied":
                if (message.cells && Array.isArray(message.cells)) {
                    const denied = message.cells as Array<{ key: string; user: CollabUser }>;
                    if (denied.length && denied[0]?.user) {
                        this.handlers.onLeaseDenied?.(
                            denied.map((cell) => cell.key),
                            denied[0].user,
                        );
                    }
                }
                break;
            case "pong":
            case "error":
                break;
        }
    }

    /** Publish the merged member list, detecting another tab's takeover. */
    private applyMembers(members: CollabMember[]): void {
        // One presence entry per user: if MY user's entry carries a
        // selection I didn't send, another tab of the same account took it
        // over — clear mine locally (silently).
        const mine = this.meUserId
            ? members.find((member) => member.userId === this.meUserId)
            : null;
        if (
            mine &&
            mine.sessionId !== this.sessionId &&
            this.lastSelection !== null &&
            !sameSelection(this.lastSelection, mine.selection)
        ) {
            // Don't resurrect the stale selection on reconnect or after
            // returning from away.
            this.lastSelection = null;
            this.handlers.onSelectionPreempted?.();
        }
        this.handlers.onMembers?.(members);
    }

    private handleClose(): void {
        this.clearTimers();
        this.ownedLeases.clear();
        this.socket = null;
        this.handlers.onConnectionChange?.("offline");
        this.scheduleReconnect();
    }

    private scheduleReconnect(): void {
        if (this.closed || this.reconnectTimer !== null) return;
        const delay = Math.min(
            RECONNECT_MAX_DELAY_MS,
            RECONNECT_BASE_DELAY_MS * 2 ** this.reconnectAttempt,
        );
        this.reconnectAttempt += 1;
        this.reconnectTimer = setTimeout(() => {
            this.reconnectTimer = null;
            void this.open();
        }, delay);
    }

    /**
     * Recompute the "away" state: inactivity beyond IDLE_TIMEOUT_MS or a
     * hidden tab. On leaving, release all leases (cells free up immediately,
     * not after the 20s TTL); on return, show up in «На форме» again.
     */
    private refreshAwayState(): void {
        const away = document.hidden || Date.now() - this.lastActivityAt > IDLE_TIMEOUT_MS;
        if (this.away === away) return;
        this.away = away;
        if (away) {
            this.releaseLeases([...this.ownedLeases]);
        } else if (this.lastSelection !== null) {
            this.send({ type: "presence", selection: this.lastSelection });
        }
    }

    private startHeartbeat(): void {
        this.heartbeatTimer = setInterval(() => {
            this.refreshAwayState();
            if (this.away) return;
            this.send({ type: "ping" });
        }, HEARTBEAT_INTERVAL_MS);
    }

    private startLeaseRenewal(): void {
        this.renewTimer = setInterval(() => {
            this.refreshAwayState();
            if (this.away || !this.ownedLeases.size) return;
            this.send({ type: "lease:renew", cells: [...this.ownedLeases] });
        }, LEASE_RENEW_INTERVAL_MS);
    }

    private attachActivityListeners(): void {
        this.lastActivityAt = Date.now();
        this.away = false;
        const bump = () => {
            this.lastActivityAt = Date.now();
        };
        const bumpThrottled = () => {
            if (Date.now() - this.lastActivityAt > 5000) this.lastActivityAt = Date.now();
        };
        const add = (
            target: Document | Window,
            name: string,
            handler: () => void,
            options?: AddEventListenerOptions,
        ) => {
            target.addEventListener(name, handler, options);
            this.activityDetach.push(() => target.removeEventListener(name, handler, options));
        };
        for (const name of ["pointerdown", "keydown", "wheel", "touchstart"] as const) {
            add(document, name, bump, { capture: true, passive: true });
        }
        add(document, "pointermove", bumpThrottled, { capture: true, passive: true });
        add(window, "focus", bump);
        add(document, "visibilitychange", () => this.refreshAwayState());
    }

    private detachActivityListeners(): void {
        for (const detach of this.activityDetach.splice(0)) detach();
    }

    private clearTimers(): void {
        if (this.reconnectTimer !== null) {
            clearTimeout(this.reconnectTimer);
            this.reconnectTimer = null;
        }
        if (this.heartbeatTimer !== null) {
            clearInterval(this.heartbeatTimer);
            this.heartbeatTimer = null;
        }
        if (this.renewTimer !== null) {
            clearInterval(this.renewTimer);
            this.renewTimer = null;
        }
    }

    private send(payload: Record<string, unknown>): void {
        const socket = this.socket;
        if (!socket || socket.readyState !== WebSocket.OPEN) return;
        socket.send(JSON.stringify(payload));
    }
}
