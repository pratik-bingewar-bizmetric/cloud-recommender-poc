import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

// Application authentication state. The session is an HttpOnly cookie established by the backend;
// NO token is ever read or stored on the client (never localStorage). Roles/org/tenant come only
// from the verified session via /auth/me. Cloud-connector auth is entirely separate and never
// grants an app session (backend decision D1).

export type AuthStatus = "checking" | "unauthenticated" | "authenticated";

export interface AuthUser {
  username: string;
  email?: string | null;
  display_name: string;
  organization: string;
  roles: string[];
}

interface AuthContextValue {
  status: AuthStatus;
  user: AuthUser | null;
  /** Called by the login screen after a successful POST /auth/login. */
  setAuthenticated: (user: AuthUser) => void;
  /** POST /auth/logout and clear state. Presence must be stopped by the caller first. */
  logout: () => Promise<void>;
  /** Re-check the session (used on OAuth return and reconnect). */
  refresh: () => Promise<void>;
  hasRole: (...roles: string[]) => boolean;
}

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");
const AUTH_SYNC_CHANNEL = "finops-auth-sync";
const AUTH_SESSION_MARKER = "finops_auth_session_active";
const AuthContext = createContext<AuthContextValue | null>(null);

function clearCloudSessionStorage(): void {
  if (typeof window === "undefined") return;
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
  } catch {
    // Ignore storage errors
  }
}

function clearAuthSessionMarker(): void {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.removeItem(AUTH_SESSION_MARKER);
  } catch {
    // Ignore storage errors
  }
}

function ensureFreshSessionMarker(): void {
  if (typeof window === "undefined") return;
  try {
    if (sessionStorage.getItem(AUTH_SESSION_MARKER) !== "1") {
      clearCloudSessionStorage();
      sessionStorage.setItem(AUTH_SESSION_MARKER, "1");
    }
  } catch {
    // Ignore storage errors
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>("checking");
  const [user, setUser] = useState<AuthUser | null>(null);

  const refresh = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE}/api/v1/auth/me`, { credentials: "include" });
      if (res.ok) {
        const data = (await res.json()) as { authenticated?: boolean; user?: AuthUser } & Partial<AuthUser>;
        const resolvedUser = data.user ?? (data.authenticated !== false && data.username ? (data as AuthUser) : null);
        if (resolvedUser && data.authenticated !== false) {
          ensureFreshSessionMarker();
          setUser(resolvedUser);
          setStatus("authenticated");
          window.dispatchEvent(new CustomEvent("finops:auth-changed", { detail: { authenticated: true } }));
          return;
        }
      }
      clearAuthSessionMarker();
      clearCloudSessionStorage();
      setUser(null);
      setStatus("unauthenticated");
      window.dispatchEvent(new CustomEvent("finops:auth-changed", { detail: { authenticated: false } }));
    } catch {
      clearAuthSessionMarker();
      clearCloudSessionStorage();
      setUser(null);
      setStatus("unauthenticated");
      window.dispatchEvent(new CustomEvent("finops:auth-changed", { detail: { authenticated: false } }));
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (typeof window === "undefined" || typeof BroadcastChannel === "undefined") return;
    const channel = new BroadcastChannel(AUTH_SYNC_CHANNEL);
    const onMessage = (event: MessageEvent<{ type?: string }>) => {
      if (event.data?.type === "logout") {
        clearAuthSessionMarker();
        clearCloudSessionStorage();
        setUser(null);
        setStatus("unauthenticated");
        window.dispatchEvent(new CustomEvent("finops:auth-changed", { detail: { authenticated: false } }));
      }
    };
    channel.addEventListener("message", onMessage);
    return () => {
      channel.removeEventListener("message", onMessage);
      channel.close();
    };
  }, []);

  const setAuthenticated = useCallback((u: AuthUser) => {
    ensureFreshSessionMarker();
    setUser(u);
    setStatus("authenticated");
    window.dispatchEvent(new CustomEvent("finops:auth-changed", { detail: { authenticated: true } }));
  }, []);

  const logout = useCallback(async () => {
    try {
      const m = typeof document !== "undefined" ? document.cookie.match(/(?:^|;\s*)finops_csrf=([^;]+)/) : null;
      await fetch(`${API_BASE}/api/v1/auth/logout`, {
        method: "POST",
        credentials: "include",
        headers: m ? { "X-CSRF-Token": decodeURIComponent(m[1]) } : {},
      });
    } finally {
      clearAuthSessionMarker();
      clearCloudSessionStorage();
      setUser(null);
      setStatus("unauthenticated");
      window.dispatchEvent(new CustomEvent("finops:auth-changed", { detail: { authenticated: false } }));
      if (typeof window !== "undefined" && typeof BroadcastChannel !== "undefined") {
        try {
          const channel = new BroadcastChannel(AUTH_SYNC_CHANNEL);
          channel.postMessage({ type: "logout" });
          channel.close();
        } catch {
          // Ignore BroadcastChannel errors
        }
      }
    }
  }, []);

  const hasRole = useCallback(
    (...roles: string[]) => roles.some((r) => user?.roles?.includes(r)),
    [user],
  );

  const value = useMemo<AuthContextValue>(
    () => ({ status, user, setAuthenticated, logout, refresh, hasRole }),
    [status, user, setAuthenticated, logout, refresh, hasRole],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within an AuthProvider");
  return ctx;
}
