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
const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>("checking");
  const [user, setUser] = useState<AuthUser | null>(null);

  const refresh = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE}/api/v1/auth/me`, { credentials: "include" });
      if (res.ok) {
        const data = (await res.json()) as AuthUser;
        setUser(data);
        setStatus("authenticated");
      } else {
        setUser(null);
        setStatus("unauthenticated");
      }
    } catch {
      setUser(null);
      setStatus("unauthenticated");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const setAuthenticated = useCallback((u: AuthUser) => {
    setUser(u);
    setStatus("authenticated");
  }, []);

  const logout = useCallback(async () => {
    try {
      await fetch(`${API_BASE}/api/v1/auth/logout`, {
        method: "POST",
        credentials: "include",
      });
    } finally {
      setUser(null);
      setStatus("unauthenticated");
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
