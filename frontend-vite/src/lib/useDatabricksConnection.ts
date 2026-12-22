import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type {
  DatabricksConnection,
  DatabricksConnectionHealth,
  DatabricksWorkspaceDiscovery,
} from "../types";
import {
  getWorkspaceDiscovery,
  getWorkspaceHealth,
  listDatabricksConnections,
  refreshWorkspaceDiscovery,
} from "./api";
import { ConnectionView, deriveConnectionView } from "./connectionState";
import {
  DEFAULT_METADATA_REFRESH_MS,
  DEFAULT_OPERATIONAL_REFRESH_MS,
} from "./refreshScheduler";

const envMs = (name: string | undefined, fallback: number): number => {
  const n = Number(name);
  return Number.isFinite(n) && n >= 5_000 ? n : fallback;
};

/** Operational refresh (health + inventory). Configurable via VITE_REFRESH_INTERVAL_MS. */
export const OPERATIONAL_REFRESH_MS = envMs(
  import.meta.env.VITE_REFRESH_INTERVAL_MS,
  DEFAULT_OPERATIONAL_REFRESH_MS
);
/** Slower-changing metadata (connection registry). */
export const METADATA_REFRESH_MS = envMs(
  import.meta.env.VITE_METADATA_REFRESH_INTERVAL_MS,
  DEFAULT_METADATA_REFRESH_MS
);

export interface DatabricksConnectionHandle {
  connections: DatabricksConnection[];
  /** Connection selected for the requested workspace (null until the registry loads). */
  connectionId: string | null;
  health: DatabricksConnectionHealth | null;
  discovery: DatabricksWorkspaceDiscovery | null;
  /** The ONLY connection state any component may render. */
  view: ConnectionView;
  isRefreshing: boolean;
  /** Last successful retrieval (ms since epoch) of health+inventory in this browser session. */
  lastSuccessAt: number | null;
  error: string | null;
  /** Manual refresh. `force` re-runs live discovery on the backend instead of reading its cache. */
  refresh: (force?: boolean) => Promise<void>;
}

interface WorkspaceCacheEntry {
  health: DatabricksConnectionHealth | null;
  discovery: DatabricksWorkspaceDiscovery | null;
  error: string | null;
  lastSuccessAt: number | null;
  lastAttemptAt: number | null;
  checked: boolean;
}

// Module-level session cache & in-flight deduplication so navigation between
// pages never resets connection state to CHECKING or revalidates PAT on every click.
let cachedConnections: DatabricksConnection[] = [];
let cachedRegistryLoaded = false;
let registryFetchedAt = 0;
let inFlightRegistryPromise: Promise<DatabricksConnection[]> | null = null;
const workspaceCache = new Map<string, WorkspaceCacheEntry>();
const inFlightWorkspaceValidations = new Map<string, Promise<void>>();
const stopOperationalPollConnections = new Set<string>();

const resolveConnectionId = (
  conns: DatabricksConnection[],
  loaded: boolean,
  workspaceIdOrConnectionId: string | null | undefined
): string | null => {
  if (!loaded || conns.length === 0 || !workspaceIdOrConnectionId) return null;
  const match = conns.find(
    (c) =>
      c.workspace_id === workspaceIdOrConnectionId ||
      c.connection_id === workspaceIdOrConnectionId
  );
  return match ? match.connection_id : null;
};

const fetchRegistryDeduplicated = async (): Promise<DatabricksConnection[]> => {
  if (inFlightRegistryPromise) {
    return inFlightRegistryPromise;
  }
  const p = (async () => {
    try {
      const conns = await listDatabricksConnections();
      cachedConnections = conns;
      cachedRegistryLoaded = true;
      registryFetchedAt = Date.now();
      return conns;
    } finally {
      inFlightRegistryPromise = null;
    }
  })();
  inFlightRegistryPromise = p;
  return p;
};

/**
 * Owns the selected Databricks workspace's connection state, health and inventory.
 * - Fetches only through the backend (no credentials in the browser).
 * - Deduplicates concurrent registry and workspace validation requests.
 * - Preserves cached state and `lastSuccessAt` across navigation without revalidating on every click.
 * - Prevents stale responses from overwriting state after workspace switching.
 * - Always clears `loading` / `isRefreshing` in `finally` on all success and error paths.
 */
export const useDatabricksConnection = (
  workspaceIdOrConnectionId: string | null | undefined,
  enabled = true
): DatabricksConnectionHandle => {
  const initialConnectionId = resolveConnectionId(
    cachedConnections,
    cachedRegistryLoaded,
    workspaceIdOrConnectionId
  );
  const initialCache = initialConnectionId
    ? workspaceCache.get(initialConnectionId)
    : undefined;

  const [connections, setConnections] = useState<DatabricksConnection[]>(cachedConnections);
  const [registryLoaded, setRegistryLoaded] = useState<boolean>(cachedRegistryLoaded);
  const [health, setHealth] = useState<DatabricksConnectionHealth | null>(
    initialCache?.health ?? null
  );
  const [discovery, setDiscovery] = useState<DatabricksWorkspaceDiscovery | null>(
    initialCache?.discovery ?? null
  );
  const [error, setError] = useState<string | null>(initialCache?.error ?? null);
  const [loading, setLoading] = useState<boolean>(false);
  const [isRefreshing, setIsRefreshing] = useState<boolean>(
    initialConnectionId ? inFlightWorkspaceValidations.has(initialConnectionId) : false
  );
  const [lastSuccessAt, setLastSuccessAt] = useState<number | null>(
    initialCache?.lastSuccessAt ?? null
  );

  const connectionId = useMemo(
    () => resolveConnectionId(connections, registryLoaded, workspaceIdOrConnectionId),
    [connections, registryLoaded, workspaceIdOrConnectionId]
  );

  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const idRef = useRef<string | null>(null);
  idRef.current = connectionId;

  const validateWorkspace = useCallback(async (id: string, force: boolean): Promise<void> => {
    const existing = inFlightWorkspaceValidations.get(id);
    if (existing) {
      if (mountedRef.current && idRef.current === id) {
        setIsRefreshing(true);
      }
      try {
        await existing;
      } finally {
        if (mountedRef.current && idRef.current === id) {
          const updated = workspaceCache.get(id);
          if (updated) {
            setHealth(updated.health);
            setDiscovery(updated.discovery);
            setError(updated.error);
            setLastSuccessAt(updated.lastSuccessAt);
          }
          setLoading(false);
          setIsRefreshing(false);
        }
      }
      return;
    }

    if (mountedRef.current && idRef.current === id) {
      setIsRefreshing(true);
    }

    const run = (async () => {
      try {
        const [discResult, healthResult] = await Promise.allSettled([
          force ? refreshWorkspaceDiscovery(id) : getWorkspaceDiscovery(id),
          getWorkspaceHealth(id),
        ]);

        const prev = workspaceCache.get(id);
        const nextHealth =
          healthResult.status === "fulfilled" ? healthResult.value : prev?.health ?? null;
        const nextDiscovery =
          discResult.status === "fulfilled" ? discResult.value : prev?.discovery ?? null;

        let nextError: string | null = null;
        if (healthResult.status === "rejected") {
          const reason = healthResult.reason;
          const status = (reason as { status?: number } | null)?.status;
          if (status === 401 || status === 403 || status === 404) {
            stopOperationalPollConnections.add(id);
          }
          nextError =
            reason instanceof Error ? reason.message : "Databricks health request failed.";
        } else if (discResult.status === "rejected") {
          const reason = discResult.reason;
          nextError =
            reason instanceof Error ? reason.message : "Databricks discovery request failed.";
        } else {
          stopOperationalPollConnections.delete(id);
        }

        const now = Date.now();
        const nextLastSuccessAt =
          healthResult.status === "fulfilled" ? now : prev?.lastSuccessAt ?? null;

        const entry: WorkspaceCacheEntry = {
          health: nextHealth,
          discovery: nextDiscovery,
          error: nextError,
          lastSuccessAt: nextLastSuccessAt,
          lastAttemptAt: now,
          checked: true,
        };
        workspaceCache.set(id, entry);

        // Only apply to React state if this workspace is still the active selection.
        if (mountedRef.current && idRef.current === id) {
          setHealth(entry.health);
          setDiscovery(entry.discovery);
          setError(entry.error);
          setLastSuccessAt(entry.lastSuccessAt);
        }
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Databricks health request failed.";
        const prev = workspaceCache.get(id);
        const entry: WorkspaceCacheEntry = {
          health: prev?.health ?? null,
          discovery: prev?.discovery ?? null,
          error: msg,
          lastSuccessAt: prev?.lastSuccessAt ?? null,
          lastAttemptAt: Date.now(),
          checked: true,
        };
        workspaceCache.set(id, entry);
        if (mountedRef.current && idRef.current === id) {
          setError(msg);
        }
      } finally {
        inFlightWorkspaceValidations.delete(id);
        if (mountedRef.current && idRef.current === id) {
          setLoading(false);
          setIsRefreshing(false);
        }
      }
    })();

    inFlightWorkspaceValidations.set(id, run);
    await run;
  }, []);

  // Registry (slow-changing): load once per session/interval, deduplicated across mounts
  useEffect(() => {
    if (!enabled) {
      setLoading(false);
      return;
    }
    let alive = true;
    const load = async (forceFetch = false) => {
      const isFresh =
        cachedRegistryLoaded && Date.now() - registryFetchedAt < METADATA_REFRESH_MS;
      if (!forceFetch && isFresh) {
        if (alive) {
          setConnections(cachedConnections);
          setRegistryLoaded(true);
        }
        return;
      }
      try {
        const conns = await fetchRegistryDeduplicated();
        if (alive) {
          setConnections(conns);
          setRegistryLoaded(true);
        }
      } catch (err) {
        if (alive) {
          cachedRegistryLoaded = true;
          setError(
            err instanceof Error
              ? err.message
              : "Databricks connection registry unavailable."
          );
          setRegistryLoaded(true);
          setLoading(false);
          const status = (err as { status?: number } | null)?.status;
          if (status === 401 || status === 403 || status === 404) {
            clearInterval(t);
          }
        }
      }
    };

    void load(false);
    const t = setInterval(() => {
      if (typeof document === "undefined" || document.visibilityState === "visible") {
        void load(true);
      }
    }, METADATA_REFRESH_MS);

    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [enabled]);

  // Workspace change: hydrate from cache immediately; only validate if never checked yet
  useEffect(() => {
    if (!enabled) {
      setLoading(false);
      setIsRefreshing(false);
      return;
    }
    if (!registryLoaded) {
      setLoading(false);
      return;
    }
    if (!connectionId) {
      setHealth(null);
      setDiscovery(null);
      setError(null);
      setLastSuccessAt(null);
      setLoading(false);
      setIsRefreshing(false);
      return;
    }

    const cached = workspaceCache.get(connectionId);
    if (cached) {
      setHealth(cached.health);
      setDiscovery(cached.discovery);
      setError(cached.error);
      setLastSuccessAt(cached.lastSuccessAt);
    } else {
      // Clear previous workspace's data immediately so it is never shown for the new workspace.
      setHealth(null);
      setDiscovery(null);
      setError(null);
      setLastSuccessAt(null);
    }

    if (cached?.checked && !inFlightWorkspaceValidations.has(connectionId)) {
      setLoading(false);
      setIsRefreshing(false);
      return;
    }

    setLoading(!cached?.health);
    void validateWorkspace(connectionId, false);
  }, [connectionId, registryLoaded, enabled, validateWorkspace]);

  // Interval refresh (paused while the tab is hidden; stops on 401/403/404; refreshes on return)
  useEffect(() => {
    if (!enabled || !connectionId) return;
    const tick = () => {
      if (stopOperationalPollConnections.has(connectionId)) return;
      if (typeof document === "undefined" || document.visibilityState === "visible") {
        void validateWorkspace(connectionId, false);
      }
    };
    const t = setInterval(tick, OPERATIONAL_REFRESH_MS);
    document.addEventListener("visibilitychange", tick);
    return () => {
      clearInterval(t);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [enabled, connectionId, validateWorkspace]);

  const refresh = useCallback(
    async (force = false) => {
      const id = idRef.current;
      if (!id) return;
      await validateWorkspace(id, force);
    },
    [validateWorkspace]
  );

  const view = useMemo(
    () =>
      deriveConnectionView({
        health,
        loading: Boolean(enabled && registryLoaded && connectionId && loading && !health),
        requestError: error,
        notConfigured: registryLoaded && connections.length === 0,
        notChecked: !enabled || (registryLoaded && !connectionId && connections.length > 0),
      }),
    [enabled, registryLoaded, connectionId, health, loading, error, connections.length]
  );

  return {
    connections,
    connectionId,
    health,
    discovery,
    view,
    isRefreshing,
    lastSuccessAt,
    error,
    refresh,
  };
};
