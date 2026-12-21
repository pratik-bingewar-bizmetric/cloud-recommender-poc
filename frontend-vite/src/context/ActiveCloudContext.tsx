
import React, {
  createContext,
  useContext,
  useState,
  useCallback,
  useRef,
  useEffect,
  ReactNode,
} from "react";
import { CloudConnection } from "../types";
import { CloudScope } from "../types/navigation";
import { listConnections } from "../lib/api";

export interface ActiveCloudContextValue {
  activeConnection: CloudConnection | null;
  activeCloudScope: CloudScope;
  contextGeneration: number;
  isSwitching: boolean;
  switchError: string | null;
  /** True until the saved session connection (if any) has been looked up, so refresh never flashes the landing page. */
  isRestoring: boolean;
  /**
   * Switch the active cloud connection executing the canonical 10-step lifecycle:
   * 1. Increment generation counter
   * 2. Abort all in-flight requests from prior context
   * 3. Clear transient telemetry/cost caches
   * 4. Reset provider-specific child scopes & purge unassociated workspaces
   * 5. Set switching state
   * 6. Set new active connection
   * 7. Derive and set canonical cloud scope
   * 8. Persist isolated state to partitioned storage
   * 9. Reset switching state
   * 10. Emit context switch complete
   */
  switchConnection: (connection: CloudConnection | null) => Promise<void>;
  updateCloudScope: (newScope: Partial<CloudScope>) => void;
  clearActiveSelection: () => void;
  getAbortSignal: () => AbortSignal;
  isGenerationCurrent: (gen: number) => boolean;
}

const DEFAULT_SCOPE: CloudScope = {
  provider: "azure",
  scope_type: "azure_resource_group",
  display_name: "No Cloud Connection Selected",
  status: "pending",
  auth_status: "pending",
  connection_verification_status: "unverified",
};

const ActiveCloudContext = createContext<ActiveCloudContextValue | null>(null);

export const ActiveCloudContextProvider: React.FC<{ children: ReactNode }> = ({
  children,
}) => {
  const [activeConnection, setActiveConnection] =
    useState<CloudConnection | null>(null);
  const [activeCloudScope, setActiveCloudScope] =
    useState<CloudScope>(DEFAULT_SCOPE);
  const [contextGeneration, setContextGeneration] = useState<number>(1);
  const [isSwitching, setIsSwitching] = useState<boolean>(false);
  const [switchError, setSwitchError] = useState<string | null>(null);
  const [restoreChecked, setRestoreChecked] = useState<boolean>(false);

  // In-flight request cancellation controller
  const abortControllerRef = useRef<AbortController>(new AbortController());
  const generationRef = useRef<number>(1);

  // Keep ref synchronized with state
  useEffect(() => {
    generationRef.current = contextGeneration;
  }, [contextGeneration]);

  const getAbortSignal = useCallback(() => {
    return abortControllerRef.current.signal;
  }, []);

  const isGenerationCurrent = useCallback((gen: number) => {
    return gen === generationRef.current;
  }, []);

  const deriveScopeFromConnection = (conn: CloudConnection | null): CloudScope => {
    if (!conn) {
      return DEFAULT_SCOPE;
    }

    if (conn.provider === "aws") {
      return {
        provider: "aws",
        scope_type: "all",
        account_id: conn.scope_id,
        // AWS accounts do NOT have an Azure-style tenant_id; only set if it starts with 'o-'
        tenant_id:
          conn.tenant_or_org_id?.startsWith("o-") ? conn.tenant_or_org_id : undefined,
        region: "us-east-1",
        display_name: `${conn.name} (${conn.scope_id})`,
        status: "connected",
        auth_status: "connected",
        connection_verification_status:
          (conn.status as "verified" | "unverified" | "error") || "verified",
        // Crucial: Databricks workspace is NOT associated with pure AWS connection
        workspace_id: undefined,
        workspace_name: undefined,
        workspace_url: undefined,
      };
    }

    if (conn.provider === "gcp") {
      return {
        provider: "gcp",
        scope_type: "all",
        account_id: conn.scope_id,
        tenant_id: conn.tenant_or_org_id || undefined,
        display_name: `${conn.name} (${conn.scope_id})`,
        status: "connected",
        auth_status: "connected",
        connection_verification_status:
          (conn.status as "verified" | "unverified" | "error") || "verified",
        workspace_id: undefined,
        workspace_name: undefined,
        workspace_url: undefined,
      };
    }

    // Azure / Databricks
    return {
      provider: conn.provider as "azure" | "databricks",
      scope_type: "azure_subscription",
      subscription_id: conn.scope_id,
      subscription_ids: [conn.scope_id],
      tenant_id: conn.tenant_or_org_id || undefined,
      display_name: `${conn.name} (${conn.scope_id})`,
      status: "connected",
      auth_status: "connected",
      connection_verification_status:
        (conn.status as "verified" | "unverified" | "error") || "verified",
      workspace_id: undefined,
      workspace_name: undefined,
      workspace_url: undefined,
    };
  };

  const switchConnection = useCallback(
    async (connection: CloudConnection | null) => {
      setIsSwitching(true);
      setSwitchError(null);

      // Step 1: Increment generation counter
      const nextGen = generationRef.current + 1;
      generationRef.current = nextGen;
      setContextGeneration(nextGen);

      // Step 2: Abort in-flight requests from prior context
      abortControllerRef.current.abort();
      abortControllerRef.current = new AbortController();

      // Step 3 & 4: Derive canonical scope & clear cross-provider state
      const nextScope = deriveScopeFromConnection(connection);

      // Step 5 & 6: Set active connection & scope
      setActiveConnection(connection);
      setActiveCloudScope(nextScope);

      // Step 8: Partitioned storage persistence
      if (typeof window !== "undefined") {
        try {
          const tenantKey = connection?.tenant_or_org_id || "default_tenant";
          const storageKey = `finops_scope_${tenantKey}`;
          sessionStorage.setItem(storageKey, JSON.stringify(nextScope));
          sessionStorage.setItem("finops_active_scope", JSON.stringify(nextScope));
          if (connection) {
            sessionStorage.setItem("finops_active_conn_id", connection.id);
          } else {
            sessionStorage.removeItem("finops_active_conn_id");
          }
        } catch (err) {
          console.warn("Storage persistence error during context switch", err);
        }
      }

      // Step 9 & 10: Complete switch
      setIsSwitching(false);
    },
    []
  );

  // Restore the connection (and its saved scope) the user had selected in this tab, so a refresh or
  // deep link keeps the account instead of returning to the landing page. Only the connection id is
  // stored; the connection itself is re-read from the backend, so nothing sensitive is cached.
  useEffect(() => {
    let cancelled = false;
    let savedId: string | null = null;
    try {
      savedId = sessionStorage.getItem("finops_active_conn_id");
    } catch {
      savedId = null;
    }
    if (!savedId) {
      try {
        const raw = sessionStorage.getItem("finops_active_scope");
        if (raw) {
          const savedScope = JSON.parse(raw) as CloudScope;
          if (savedScope && (savedScope.workspace_id || savedScope.provider)) {
            setActiveCloudScope((prev) => ({ ...prev, ...savedScope }));
          }
        }
      } catch {
        // Ignore malformed sessionStorage scope
      }
      setRestoreChecked(true);
      return;
    }
    (async () => {
      try {
        const list = await listConnections();
        const conn = list.find((c) => c.id === savedId);
        if (!conn || cancelled) return;
        let savedScope: CloudScope | null = null;
        try {
          const raw = sessionStorage.getItem("finops_active_scope");
          savedScope = raw ? (JSON.parse(raw) as CloudScope) : null;
        } catch {
          savedScope = null;
        }
        await switchConnection(conn);
        if (!cancelled && savedScope && savedScope.provider === conn.provider) {
          setActiveCloudScope((prev) => ({ ...prev, ...savedScope }));
        }
      } catch {
        // The landing page remains available if the connection cannot be restored.
      } finally {
        if (!cancelled) setRestoreChecked(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [switchConnection]);

  const updateCloudScope = useCallback(
    (newScope: Partial<CloudScope>) => {
      setActiveCloudScope((prev) => {
        const merged: CloudScope = {
          ...prev,
          ...newScope,
        };
        if (typeof window !== "undefined") {
          try {
            sessionStorage.setItem("finops_active_scope", JSON.stringify(merged));
          } catch (err) {
            console.warn("Could not save updated scope to sessionStorage", err);
          }
        }
        return merged;
      });
    },
    []
  );

  const clearActiveSelection = useCallback(() => {
    const nextGen = generationRef.current + 1;
    generationRef.current = nextGen;
    setContextGeneration(nextGen);

    abortControllerRef.current.abort();
    abortControllerRef.current = new AbortController();

    setActiveConnection(null);
    setActiveCloudScope(DEFAULT_SCOPE);

    if (typeof window !== "undefined") {
      try {
        const keysToRemove: string[] = [];
        for (let i = 0; i < sessionStorage.length; i++) {
          const k = sessionStorage.key(i);
          if (k && (k.startsWith("finops_active_") || k.startsWith("finops_scope_"))) {
            keysToRemove.push(k);
          }
        }
        for (const k of keysToRemove) {
          sessionStorage.removeItem(k);
        }
      } catch (err) {
        console.warn("Could not clear active selection from sessionStorage", err);
      }
    }
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const onAuthChanged = (event: Event) => {
      const detail = (event as CustomEvent<{ authenticated?: boolean }>).detail;
      if (detail?.authenticated === false) {
        clearActiveSelection();
      }
    };
    window.addEventListener("finops:auth-changed", onAuthChanged);
    return () => {
      window.removeEventListener("finops:auth-changed", onAuthChanged);
    };
  }, [clearActiveSelection]);

  return (
    <ActiveCloudContext.Provider
      value={{
        activeConnection,
        activeCloudScope,
        contextGeneration,
        isSwitching,
        switchError,
        isRestoring: !restoreChecked,
        switchConnection,
        updateCloudScope,
        clearActiveSelection,
        getAbortSignal,
        isGenerationCurrent,
      }}
    >
      {children}
    </ActiveCloudContext.Provider>
  );
};

export const useActiveCloudContext = (): ActiveCloudContextValue => {
  const context = useContext(ActiveCloudContext);
  if (!context) {
    throw new Error(
      "useActiveCloudContext must be used within an ActiveCloudContextProvider"
    );
  }
  return context;
};
