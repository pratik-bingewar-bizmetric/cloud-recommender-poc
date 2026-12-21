"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  ApiError,
  CustomerRefreshSettings,
  DataPublicationVersionResponse,
  getPublicationVersion,
  getRefreshSettings,
  RefreshMode,
  RefreshTriggerPayload,
  RefreshTriggerResponse,
  RefreshUiState,
  sendPresenceHeartbeat,
  sendPresenceLogout,
  triggerScopedRefresh,
} from "./api";

/**
 * Phase 05.8-H.2 refresh contract: viewers reload persisted data; only FinOpsAnalyst/FinOpsAdmin
 * may request provider ingestion (server enforces; 403 INSUFFICIENT_ROLE_FOR_PROVIDER_REFRESH).
 */
export type RefreshKind = "persisted_data" | "provider_ingestion";
export const PROVIDER_REFRESH_ROLES: readonly string[] = ["FinOpsAdmin", "FinOpsAnalyst"];
/** Lightweight publication-version reconciliation cadence (no full-data polling). */
export const VERSION_POLL_MS = 5000;
const SIGNED_OUT_LOCAL_CHECK_MS = 1000;
const SIGNED_OUT_MAX_BACKOFF_MS = 60000;
const VERSION_CHANNEL = "finops-publication-version";

export function canRequestProviderRefresh(roles: readonly string[]): boolean {
  return roles.some((r) => PROVIDER_REFRESH_ROLES.includes(r));
}

/** provider_ingestion only for role holders AND a connection-scoped refresh; else persisted_data. */
export function chooseRefreshKind(
  roles: readonly string[],
  payload: Pick<RefreshTriggerPayload, "connection_id"> & { refresh_kind?: RefreshKind },
): RefreshKind {
  if (payload.refresh_kind === "persisted_data") return "persisted_data";
  if (!canRequestProviderRefresh(roles) || !payload.connection_id) return "persisted_data";
  return "provider_ingestion";
}

/** Non-HttpOnly CSRF cookie set at sign-in and deleted at sign-out (local check, no network). */
function csrfCookieValue(): string | null {
  if (typeof document === "undefined") return null;
  const m = document.cookie.match(/(?:^|;\s*)finops_csrf=([^;]*)/);
  return m?.[1] ? m[1] : null;
}

export interface RefreshState {
  publicationVersion: number;
  lastUpdatedAt: string | null;
  nextScheduledAt: string | null;
  autoRefreshEnabled: boolean;
  refreshMode: RefreshMode;
  refreshState: RefreshUiState;
  activeSessionsCount: number;
  pausedUntil: string | null;
  settings: CustomerRefreshSettings | null;
  connectedSse: boolean;
  /** True once the server accepted this tab's presence (signed in). Gates all network sync. */
  signedIn: boolean;
  /** Roles of the signed-in user (from /auth/me); drives refresh_kind. */
  roles: string[];
  canRefreshProvider: boolean;
  activeScopes: Record<string, boolean>;
  scopeErrors: Record<string, string | null>;
  scopeMessages: Record<string, string | null>;
  triggerRefresh: (
    payload: RefreshTriggerPayload & { refresh_kind?: RefreshKind },
  ) => Promise<RefreshTriggerResponse | null>;
  reloadSettings: () => Promise<void>;
  logoutPresence: () => Promise<void>;
}

const RefreshCoordinatorContext = createContext<RefreshState | null>(null);

const configuredApiUrl = process.env.NEXT_PUBLIC_API_URL;
const API_BASE_URL =
  typeof window !== "undefined"
    ? configuredApiUrl &&
      !configuredApiUrl.startsWith("http://localhost:8000") &&
      !configuredApiUrl.startsWith("http://127.0.0.1:8000")
      ? configuredApiUrl
      : "/api/v1"
    : configuredApiUrl || "http://127.0.0.1:8000/api/v1";

export function RefreshCoordinatorProvider({ children }: { children: React.ReactNode }) {
  const [publicationVersion, setPublicationVersion] = useState<number>(1);
  const [versionObservedAt, setVersionObservedAt] = useState<number | null>(null);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<string | null>(null);
  const [nextScheduledAt, setNextScheduledAt] = useState<string | null>(null);
  const [autoRefreshEnabled, setAutoRefreshEnabled] = useState<boolean>(true);
  const [refreshMode, setRefreshMode] = useState<RefreshMode>("ACTIVE_SESSION_ONLY");
  const [refreshState, setRefreshState] = useState<RefreshUiState>("ACTIVE");
  const [activeSessionsCount, setActiveSessionsCount] = useState<number>(1);
  const [pausedUntil, setPausedUntil] = useState<string | null>(null);
  const [settings, setSettings] = useState<CustomerRefreshSettings | null>(null);
  const [connectedSse, setConnectedSse] = useState<boolean>(false);
  const [signedIn, setSignedIn] = useState<boolean>(false);
  const [roles, setRoles] = useState<string[]>([]);
  const [activeScopes, setActiveScopes] = useState<Record<string, boolean>>({});
  const [scopeErrors, setScopeErrors] = useState<Record<string, string | null>>({});
  const [scopeMessages, setScopeMessages] = useState<Record<string, string | null>>({});
  const sessionIdRef = useRef<string>("");
  const versionRef = useRef<number>(1);
  const tenantRef = useRef<string | null>(null);
  const rolesRef = useRef<string[]>([]);
  const probeRef = useRef<HTMLSpanElement | null>(null);
  const pollCountRef = useRef<number>(0);
  const lastSharedVersionAtRef = useRef<number>(0);
  const channelRef = useRef<BroadcastChannel | null>(null);
  // Signed-out handling: wait (locally) for a NEW sign-in cookie instead of polling the API.
  const failCookieRef = useRef<string | null | undefined>(undefined);
  const failCountRef = useRef<number>(0);
  const nextNetworkAtRef = useRef<number>(0);

  if (typeof window !== "undefined" && !sessionIdRef.current) {
    const existing = window.sessionStorage.getItem("finops_presence_session_id");
    const sid =
      existing ||
      (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : `sess-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`);
    window.sessionStorage.setItem("finops_presence_session_id", sid);
    sessionIdRef.current = sid;
  }

  const markProbe = useCallback((key: string, value: string) => {
    if (probeRef.current) probeRef.current.setAttribute(key, value);
  }, []);

  /**
   * Accept a publication version for a tenant. Versions are monotonic per tenant only: a tenant
   * switch in the same tab (sign-out, sign-in as another org) resets the baseline instead of
   * ignoring the new tenant's lower numbers (which would hide its updates).
   */
  const acceptVersion = useCallback(
    (tenantId: string | null | undefined, v: number, fromPeer = false) => {
      if (typeof v !== "number" || !Number.isFinite(v)) return;
      const switched = Boolean(tenantId && tenantRef.current && tenantId !== tenantRef.current);
      if (fromPeer && (!tenantId || tenantId !== tenantRef.current)) return; // never cross tenants
      if (tenantId) tenantRef.current = tenantId;
      if (switched || v > versionRef.current) {
        versionRef.current = v;
        setPublicationVersion(v);
        setVersionObservedAt(Date.now());
        if (!fromPeer && tenantRef.current && channelRef.current) {
          try {
            channelRef.current.postMessage({ tenant_id: tenantRef.current, version: v });
          } catch {
            // channel closed
          }
        }
      }
    },
    [],
  );

  const applyVersionInfo = useCallback(
    (v: DataPublicationVersionResponse) => {
      acceptVersion(v.tenant_id, v.data_publication_version);
      setLastUpdatedAt(v.updated_at);
      setNextScheduledAt(v.refresh_state === "ACTIVE" ? v.next_scheduled_refresh_at : null);
      setAutoRefreshEnabled(v.auto_refresh_enabled);
      if (v.refresh_mode) setRefreshMode(v.refresh_mode);
      if (v.refresh_state) setRefreshState(v.refresh_state);
      if (typeof v.active_sessions_count === "number") setActiveSessionsCount(v.active_sessions_count);
      setPausedUntil(v.paused_until);
    },
    [acceptVersion],
  );

  const loadRoles = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE_URL}/auth/me`, { credentials: "include" });
      if (!res.ok) return;
      const data = (await res.json()) as { user?: { roles?: unknown } };
      const r = Array.isArray(data?.user?.roles)
        ? (data.user!.roles as unknown[]).map((x) => String(x))
        : [];
      rolesRef.current = r;
      setRoles(r);
    } catch {
      // roles stay empty => persisted_data only (server remains the authority)
    }
  }, []);

  const reloadSettings = useCallback(async () => {
    try {
      const [s, v] = await Promise.all([
        getRefreshSettings().catch(() => null),
        getPublicationVersion().catch(() => null),
      ]);
      if (s) {
        setSettings(s);
        setAutoRefreshEnabled(s.auto_refresh_enabled);
        setPausedUntil(s.paused_until);
        acceptVersion(s.tenant_id, s.data_publication_version);
      }
      if (v) {
        applyVersionInfo(v);
      }
    } catch {
      // Non-fatal on unauthenticated boot
    }
  }, [acceptVersion, applyVersionInfo]);

  const heartbeatSeconds = Math.max(10, Number(settings?.heartbeat_interval_seconds) || 30);
  const heartbeatSecondsRef = useRef<number>(heartbeatSeconds);
  heartbeatSecondsRef.current = heartbeatSeconds;
  const heartbeatOkRef = useRef<boolean>(false);
  const authBlockedRef = useRef<boolean>(false);
  const connectedSseRef = useRef<boolean>(false);

  const onSignedOut = useCallback(() => {
    if (heartbeatOkRef.current) {
      rolesRef.current = [];
      setRoles([]);
    }
    heartbeatOkRef.current = false;
    connectedSseRef.current = false;
    setConnectedSse(false);
    setSignedIn(false);
  }, []);

  // Active-session presence heartbeat (configured cadence while visible; none while hidden;
  // deactivate on close). While signed out NO request is sent on a timer: the tab checks the
  // local sign-in cookie every second and retries at once when a new sign-in appears, with a
  // bounded backoff (<= 60 s) as the only network fallback (bearer/dev-auth deployments).
  useEffect(() => {
    if (typeof window === "undefined") return;
    const sid = sessionIdRef.current;
    if (!sid) return;
    let cancelled = false;
    let timer: number | undefined;
    let inFlightHeartbeat = false;

    const pushHeartbeat = async (vis: "visible" | "hidden" | "closing"): Promise<boolean> => {
      if (inFlightHeartbeat && vis === "visible") return heartbeatOkRef.current;
      inFlightHeartbeat = true;
      try {
        const res = await sendPresenceHeartbeat(sid, vis);
        if (cancelled) return false;
        authBlockedRef.current = false;
        setActiveSessionsCount(res.active_sessions_count);
        setRefreshState(res.login_catchup_triggered ? "CATCHING_UP" : res.refresh_state);
        setNextScheduledAt(res.refresh_state === "ACTIVE" ? res.next_scheduled_refresh_at : null);
        acceptVersion(res.tenant_id, res.data_publication_version);
        if (!heartbeatOkRef.current && vis === "visible") {
          // First accepted heartbeat after boot or sign-in: pick up tenant settings/version/roles.
          void reloadSettings();
          void loadRoles();
        }
        heartbeatOkRef.current = true;
        failCountRef.current = 0;
        failCookieRef.current = undefined;
        setSignedIn(true);
        return true;
      } catch (err) {
        onSignedOut();
        failCountRef.current += 1;
        failCookieRef.current = csrfCookieValue();
        const isAuthFailure = err instanceof ApiError && (err.status === 401 || err.status === 403);
        if (isAuthFailure) {
          // Never continuously retry 401/403; wait for a new sign-in event or cookie.
          authBlockedRef.current = true;
          nextNetworkAtRef.current = Number.POSITIVE_INFINITY;
        } else {
          const baseDelay = Math.min(
            SIGNED_OUT_MAX_BACKOFF_MS,
            5000 * 2 ** Math.max(0, failCountRef.current - 1),
          );
          const jitter = Math.floor(Math.random() * 1000);
          nextNetworkAtRef.current = Date.now() + baseDelay + jitter;
        }
        return false;
      } finally {
        inFlightHeartbeat = false;
      }
    };

    const schedule = (ms: number) => {
      if (cancelled) return;
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        void tick();
      }, ms);
    };

    const tick = async () => {
      if (cancelled) return;
      if (document.visibilityState !== "visible") return; // resumed by visibilitychange
      const cookie = csrfCookieValue();
      // Do not fire presence heartbeat before authentication completes if no CSRF cookie exists
      // and we haven't been notified of an authenticated session.
      if (!heartbeatOkRef.current && !cookie && authBlockedRef.current) {
        schedule(SIGNED_OUT_LOCAL_CHECK_MS);
        return;
      }
      if (!heartbeatOkRef.current && failCookieRef.current !== undefined) {
        const newSignIn = cookie !== null && cookie !== failCookieRef.current;
        if (newSignIn) {
          authBlockedRef.current = false;
        } else if (authBlockedRef.current || Date.now() < nextNetworkAtRef.current) {
          schedule(SIGNED_OUT_LOCAL_CHECK_MS);
          return;
        }
      }
      const ok = await pushHeartbeat("visible");
      schedule(ok ? heartbeatSecondsRef.current * 1000 : SIGNED_OUT_LOCAL_CHECK_MS);
    };

    const onAuthChanged = (evt: Event) => {
      const detail = (evt as CustomEvent<{ authenticated?: boolean }>).detail;
      if (detail?.authenticated) {
        authBlockedRef.current = false;
        failCookieRef.current = undefined;
        failCountRef.current = 0;
        nextNetworkAtRef.current = 0;
        if (document.visibilityState === "visible") {
          window.clearTimeout(timer);
          void tick();
        }
      } else {
        authBlockedRef.current = true;
        onSignedOut();
        window.clearTimeout(timer);
      }
    };

    // Wait for CSRF cookie or auth-changed event before starting heartbeat on boot.
    if (!csrfCookieValue()) {
      authBlockedRef.current = true;
    } else if (document.visibilityState === "hidden") {
      void pushHeartbeat("hidden");
    } else {
      void tick();
    }

    const onVisibilityChange = () => {
      if (document.visibilityState === "hidden") {
        window.clearTimeout(timer);
        if (heartbeatOkRef.current) void pushHeartbeat("hidden");
      } else {
        void tick();
        if (heartbeatOkRef.current) {
          void getPublicationVersion()
            .then((v) => applyVersionInfo(v))
            .catch(() => undefined);
        }
      }
    };

    const onPageHide = () => {
      if (heartbeatOkRef.current) void pushHeartbeat("closing");
    };

    window.addEventListener("finops:auth-changed", onAuthChanged);
    document.addEventListener("visibilitychange", onVisibilityChange);
    window.addEventListener("pagehide", onPageHide);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      window.removeEventListener("finops:auth-changed", onAuthChanged);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      window.removeEventListener("pagehide", onPageHide);
    };
  }, [acceptVersion, applyVersionInfo, loadRoles, onSignedOut, reloadSettings]);

  const logoutPresence = useCallback(async () => {
    const sid = sessionIdRef.current;
    if (!sid) return;
    // Stop all sync first so no heartbeat can re-create the lease between here and /auth/logout.
    heartbeatOkRef.current = false;
    failCookieRef.current = csrfCookieValue();
    failCountRef.current = 1;
    nextNetworkAtRef.current = Date.now() + SIGNED_OUT_MAX_BACKOFF_MS;
    setSignedIn(false);
    rolesRef.current = [];
    setRoles([]);
    await sendPresenceLogout(sid).catch(() => undefined);
    setRefreshState("PAUSED_INACTIVE");
    setActiveSessionsCount(0);
    setNextScheduledAt(null);
  }, []);

  // Cross-tab sharing of observed versions (same browser => same signed-in tenant). A tab that
  // just received a peer's fresh version skips its own poll, so N visible tabs do not multiply
  // version requests; provider work is never triggered by tabs at all.
  useEffect(() => {
    if (typeof window === "undefined" || typeof BroadcastChannel === "undefined") return;
    const ch = new BroadcastChannel(VERSION_CHANNEL);
    channelRef.current = ch;
    ch.onmessage = (evt: MessageEvent) => {
      const data = evt.data as { tenant_id?: string; version?: number } | null;
      if (!data || typeof data.version !== "number") return;
      if (!heartbeatOkRef.current || !data.tenant_id || data.tenant_id !== tenantRef.current) return;
      lastSharedVersionAtRef.current = Date.now();
      acceptVersion(data.tenant_id, data.version, true);
    };
    return () => {
      channelRef.current = null;
      ch.close();
    };
  }, [acceptVersion]);

  // SSE subscription + fallback 5 s version poll (only when SSE is disconnected).
  useEffect(() => {
    if (typeof window === "undefined" || !signedIn) {
      markProbe("data-polling-active", "false");
      connectedSseRef.current = false;
      setConnectedSse(false);
      return;
    }
    markProbe("data-polling-active", "true");

    let es: EventSource | null = null;
    let disposed = false;
    let reconnectTimer: number | undefined;
    let sseFailCount = 0;
    let checkingAuth = false;
    let inFlightPoll = false;

    // The API emits unnamed `data:` frames whose JSON carries an `event` field, so they arrive
    // on `onmessage` (named addEventListener handlers never fire for them).
    const onFrame = (evt: MessageEvent) => {
      try {
        const parsed = JSON.parse(evt.data) as {
          event?: string;
          tenant_id?: string;
          data_publication_version?: number;
        };
        if (parsed.event === "connected") {
          // (Re)connected: reconcile the durable version in case events were missed.
          void getPublicationVersion()
            .then((v) => applyVersionInfo(v))
            .catch(() => undefined);
          return;
        }
        if (parsed.event === "settings_updated") {
          void reloadSettings();
          return;
        }
        if (typeof parsed.data_publication_version === "number") {
          acceptVersion(parsed.tenant_id, parsed.data_publication_version);
          setLastUpdatedAt(new Date().toISOString());
        }
      } catch {
        // ignore malformed SSE payload / keepalive comments
      }
    };

    const verifySessionAndReconnect = async () => {
      if (disposed || checkingAuth) return;
      checkingAuth = true;
      try {
        const res = await fetch(`${API_BASE_URL}/auth/me`, { credentials: "include" });
        if (disposed) return;
        if (res.status === 401 || res.status === 403) {
          authBlockedRef.current = true;
          onSignedOut();
          return;
        }
        if (res.ok) {
          const data = (await res.json().catch(() => null)) as { authenticated?: boolean } | null;
          if (data && data.authenticated === false) {
            authBlockedRef.current = true;
            onSignedOut();
            return;
          }
        }
      } catch {
        // Transient network error; keep session and retry SSE with backoff.
      } finally {
        checkingAuth = false;
      }
      if (disposed) return;
      sseFailCount += 1;
      const delay = Math.min(60_000, 2000 * 2 ** Math.min(sseFailCount - 1, 5)) + Math.floor(Math.random() * 1000);
      window.clearTimeout(reconnectTimer);
      reconnectTimer = window.setTimeout(connect, delay);
    };

    const connect = () => {
      if (disposed) return;
      if (es) {
        es.close();
        es = null;
      }
      try {
        es = new EventSource(`${API_BASE_URL}/refresh/events`, { withCredentials: true });
        es.onopen = () => {
          sseFailCount = 0;
          connectedSseRef.current = true;
          setConnectedSse(true);
        };
        es.onmessage = onFrame;
        es.onerror = () => {
          connectedSseRef.current = false;
          setConnectedSse(false);
          // EventSource hides HTTP status; close the failed stream and run one /auth/me check
          // to distinguish 401/403 (stop retrying) from transient stream drops (backoff).
          if (es) {
            es.close();
            es = null;
          }
          void verifySessionAndReconnect();
        };
      } catch {
        connectedSseRef.current = false;
        setConnectedSse(false);
      }
    };
    connect();

    // Fallback polling ONLY when SSE is not connected, tab is visible, and no poll is in flight.
    const pollTimer = window.setInterval(() => {
      if (connectedSseRef.current) return;
      if (document.visibilityState === "hidden" || !heartbeatOkRef.current) return;
      if (inFlightPoll) return;
      if (Date.now() - lastSharedVersionAtRef.current < VERSION_POLL_MS - 500) return;
      inFlightPoll = true;
      pollCountRef.current += 1;
      markProbe("data-version-polls", String(pollCountRef.current));
      markProbe("data-last-poll-at", String(Date.now()));
      void getPublicationVersion()
        .then((v) => {
          applyVersionInfo(v);
          // Share every poll result (changed or not) so sibling tabs skip their own poll.
          try {
            channelRef.current?.postMessage({ tenant_id: v.tenant_id, version: v.data_publication_version });
          } catch {
            // channel closed
          }
        })
        .catch((err) => {
          if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
            authBlockedRef.current = true;
            onSignedOut();
          }
        })
        .finally(() => {
          inFlightPoll = false;
        });
    }, VERSION_POLL_MS);

    return () => {
      disposed = true;
      window.clearTimeout(reconnectTimer);
      if (es) {
        es.close();
        es = null;
      }
      connectedSseRef.current = false;
      window.clearInterval(pollTimer);
      markProbe("data-polling-active", "false");
    };
  }, [signedIn, acceptVersion, applyVersionInfo, reloadSettings, markProbe, onSignedOut]);

  const triggerRefresh = useCallback(
    async (
      payload: RefreshTriggerPayload & { refresh_kind?: RefreshKind },
    ): Promise<RefreshTriggerResponse | null> => {
      const key = payload.scope_key || `${payload.provider || "all"}:${payload.data_sources.join(",")}`;
      setActiveScopes((prev) => ({ ...prev, [key]: true }));
      setScopeErrors((prev) => ({ ...prev, [key]: null }));
      const send = (kind: RefreshKind) => {
        const body: RefreshTriggerPayload & { refresh_kind: RefreshKind } = {
          ...payload,
          refresh_kind: kind,
        };
        return triggerScopedRefresh(body);
      };
      try {
        const kind = chooseRefreshKind(rolesRef.current, payload);
        let res: RefreshTriggerResponse;
        try {
          res = await send(kind);
        } catch (err) {
          const code =
            err instanceof ApiError
              ? (err.detail as { error_code?: string } | undefined)?.error_code
              : undefined;
          if (kind === "provider_ingestion" && code === "INSUFFICIENT_ROLE_FOR_PROVIDER_REFRESH") {
            // Stale role view: fall back to reloading stored data (always allowed).
            rolesRef.current = rolesRef.current.filter((r) => !PROVIDER_REFRESH_ROLES.includes(r));
            setRoles(rolesRef.current);
            res = await send("persisted_data");
          } else {
            throw err;
          }
        }
        acceptVersion(null, res.data_publication_version);
        setLastUpdatedAt(res.triggered_at);
        setScopeMessages((prev) => ({ ...prev, [key]: res.message }));
        return res;
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Refresh failed";
        setScopeErrors((prev) => ({ ...prev, [key]: msg }));
        return null;
      } finally {
        setActiveScopes((prev) => ({ ...prev, [key]: false }));
      }
    },
    [acceptVersion],
  );

  const canRefreshProvider = canRequestProviderRefresh(roles);

  const value = useMemo<RefreshState>(
    () => ({
      publicationVersion,
      lastUpdatedAt,
      nextScheduledAt,
      autoRefreshEnabled,
      refreshMode,
      refreshState,
      activeSessionsCount,
      pausedUntil,
      settings,
      connectedSse,
      signedIn,
      roles,
      canRefreshProvider,
      activeScopes,
      scopeErrors,
      scopeMessages,
      triggerRefresh,
      reloadSettings,
      logoutPresence,
    }),
    [
      publicationVersion,
      lastUpdatedAt,
      nextScheduledAt,
      autoRefreshEnabled,
      refreshMode,
      refreshState,
      activeSessionsCount,
      pausedUntil,
      settings,
      connectedSse,
      signedIn,
      roles,
      canRefreshProvider,
      activeScopes,
      scopeErrors,
      scopeMessages,
      triggerRefresh,
      reloadSettings,
      logoutPresence,
    ],
  );

  return (
    <RefreshCoordinatorContext.Provider value={value}>
      {/* Non-visual state probe for browser acceptance tests (no identifiers or secrets). */}
      <span
        hidden
        ref={probeRef}
        data-testid="refresh-coordinator-probe"
        data-publication-version={publicationVersion}
        data-version-observed-at={versionObservedAt ?? ""}
        data-refresh-state={refreshState}
        data-active-sessions={activeSessionsCount}
        data-sse-connected={connectedSse ? "true" : "false"}
        data-heartbeat-ok={signedIn ? "true" : "false"}
        data-heartbeat-seconds={heartbeatSeconds}
        data-refresh-kind={canRefreshProvider ? "provider_ingestion" : "persisted_data"}
      />
      {children}
    </RefreshCoordinatorContext.Provider>
  );
}

/** Ends this tab's presence lease immediately (call BEFORE the auth logout, while still signed in). */
export function useLogoutPresence(): () => Promise<void> {
  const ctx = useContext(RefreshCoordinatorContext);
  return ctx?.logoutPresence ?? (async () => undefined);
}

export function useDataPublicationVersion(): number {
  const ctx = useContext(RefreshCoordinatorContext);
  return ctx?.publicationVersion ?? 1;
}

export interface UseRefreshManagerOptions {
  scopeKey: string;
  provider?: string | null;
  connectionId?: string | null;
  workspaceId?: string | null;
  dataSources: string[];
  triggerType?: RefreshTriggerPayload["trigger_type"];
  /** Force a kind; default is role-derived (see chooseRefreshKind). */
  refreshKind?: RefreshKind;
  onRefresh?: () => Promise<void> | void;
  isActive?: boolean;
}

export function useRefreshManager(opts: UseRefreshManagerOptions) {
  const ctx = useContext(RefreshCoordinatorContext);
  const pubVersion = ctx?.publicationVersion ?? 1;
  const lastSeenVersionRef = useRef<number>(pubVersion);
  const dirtyWhileInactiveRef = useRef<boolean>(false);
  const onRefreshRef = useRef(opts.onRefresh);
  onRefreshRef.current = opts.onRefresh;
  const isActive = opts.isActive ?? true;

  // Auto-sync when the publication version changes (a tenant switch can lower it), deferring
  // until an inactive tab becomes active. Only the changed scope's own loader runs.
  useEffect(() => {
    if (pubVersion !== lastSeenVersionRef.current) {
      lastSeenVersionRef.current = pubVersion;
      if (isActive) {
        dirtyWhileInactiveRef.current = false;
        void onRefreshRef.current?.();
      } else {
        dirtyWhileInactiveRef.current = true;
      }
    }
  }, [pubVersion, isActive]);

  useEffect(() => {
    if (isActive && dirtyWhileInactiveRef.current) {
      dirtyWhileInactiveRef.current = false;
      void onRefreshRef.current?.();
    }
  }, [isActive]);

  const [localSpinning, setLocalSpinning] = useState(false);
  const triggerRefreshRef = useRef(ctx?.triggerRefresh);
  triggerRefreshRef.current = ctx?.triggerRefresh;
  const dataSourcesKey = opts.dataSources.join(",");

  const refreshNow = useCallback(async () => {
    setLocalSpinning(true);
    try {
      if (triggerRefreshRef.current) {
        const res = await triggerRefreshRef.current({
          provider: opts.provider,
          connection_id: opts.connectionId,
          workspace_id: opts.workspaceId,
          data_sources: dataSourcesKey ? dataSourcesKey.split(",") : [],
          trigger_type: opts.triggerType ?? "MANUAL_PAGE",
          scope_key: opts.scopeKey,
          refresh_kind: opts.refreshKind,
        });
        if (res && typeof res.data_publication_version === "number") {
          lastSeenVersionRef.current = Math.max(
            lastSeenVersionRef.current,
            res.data_publication_version,
          );
        }
      }
      await onRefreshRef.current?.();
    } finally {
      setLocalSpinning(false);
    }
  }, [
    opts.provider,
    opts.connectionId,
    opts.workspaceId,
    dataSourcesKey,
    opts.triggerType,
    opts.scopeKey,
    opts.refreshKind,
  ]);

  return {
    isRefreshing: localSpinning || Boolean(ctx?.activeScopes[opts.scopeKey]),
    error: ctx?.scopeErrors[opts.scopeKey] ?? null,
    statusMessage: ctx?.scopeMessages[opts.scopeKey] ?? null,
    lastUpdatedAt: ctx?.lastUpdatedAt ?? null,
    nextScheduledAt: ctx?.nextScheduledAt ?? null,
    autoRefreshEnabled: ctx?.autoRefreshEnabled ?? true,
    refreshState: ctx?.refreshState ?? "ACTIVE",
    activeSessionsCount: ctx?.activeSessionsCount ?? 0,
    pausedUntil: ctx?.pausedUntil ?? null,
    publicationVersion: pubVersion,
    canRefreshProvider: ctx?.canRefreshProvider ?? false,
    refreshKind: opts.refreshKind ?? chooseRefreshKind(ctx?.roles ?? [], { connection_id: opts.connectionId }),
    refreshNow,
  };
}
