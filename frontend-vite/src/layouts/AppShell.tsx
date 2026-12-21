import { useCallback, useEffect, useMemo, useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { Sidebar } from "../components/Sidebar";
import type { ViewMode } from "../components/Sidebar";
import { TopNav } from "../components/TopNav";
import { useAuth } from "../context/AuthContext";
import { useLogoutPresence } from "../lib/refreshCoordinator";
import { checkBackendHealth } from "../lib/api";

const VIEWS: ViewMode[] = [
  "dashboard",
  "architect",
  "inventory",
  "monitoring",
  "compare",
  "configuration",
  "databricks",
  "finops",
  "connections",
  "aws",
  "access-requests",
  "settings",
];

function viewFromPath(pathname: string): ViewMode {
  const seg = pathname.replace(/^\/+/, "").split("/")[0];
  return (VIEWS as string[]).includes(seg) ? (seg as ViewMode) : "dashboard";
}

/** Authenticated application shell: sidebar, top navigation, user menu, responsive mobile drawer
 *  and the routed content outlet. Business views render as honest placeholders until Phase 06.3. */
export function AppShell() {
  const location = useLocation();
  const navigate = useNavigate();
  const { user, logout } = useAuth();
  const stopPresence = useLogoutPresence();

  const [isCollapsed, setCollapsed] = useState(false);
  const [isMobileOpen, setMobileOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);
  const [backendStatus, setBackendStatus] = useState<"checking" | "online" | "offline">("checking");

  const currentView = useMemo(() => viewFromPath(location.pathname), [location.pathname]);

  useEffect(() => {
    let active = true;
    checkBackendHealth()
      .then((r) => active && setBackendStatus(r.status ? "online" : "offline"))
      .catch(() => active && setBackendStatus("offline"));
    return () => {
      active = false;
    };
  }, []);

  const onViewChange = useCallback(
    (view: ViewMode) => {
      setMobileOpen(false);
      navigate(`/${view}`);
    },
    [navigate],
  );

  const onLogout = useCallback(async () => {
    // Stop the active-session presence lease first (still authenticated) so automatic refresh
    // stops immediately, then clear the session.
    await stopPresence();
    await logout();
    navigate("/login", { replace: true });
  }, [stopPresence, logout, navigate]);

  return (
    <div className="flex min-h-dvh bg-background font-sans text-foreground">
      <Sidebar
        currentView={currentView}
        onViewChange={onViewChange}
        isCollapsed={isCollapsed}
        onToggleCollapse={() => setCollapsed((c) => !c)}
        isMobileOpen={isMobileOpen}
        onCloseMobile={() => setMobileOpen(false)}
        onOpenSettings={() => navigate("/settings")}
      />
      <div className={`flex min-w-0 flex-1 flex-col transition-all duration-200 ${
        isCollapsed ? "sm:pl-16" : "sm:pl-64"
      }`}>
        <div className="flex items-center gap-2 border-b border-navy-100 bg-surface">
          <div className="min-w-0 flex-1">
            <TopNav
              backendStatus={backendStatus}
              aiStatus="standby"
              pricingStatus="standby"
              monthlyTotal={null}
              onOpenMobileMenu={() => setMobileOpen(true)}
              onScrollToCost={() => {}}
              searchQuery={searchQuery}
              onSearchChange={setSearchQuery}
              connectedScope={null}
            />
          </div>
          <div className="relative shrink-0 pr-3">
            <button
              type="button"
              onClick={() => setMenuOpen((o) => !o)}
              className="flex items-center gap-2 rounded-lg px-3 py-1.5 text-sm font-medium text-navy-700 hover:bg-navy-50"
              aria-haspopup="menu"
              aria-expanded={menuOpen}
            >
              <span className="grid h-7 w-7 place-items-center rounded-full bg-brand-600 text-xs font-semibold text-white">
                {(user?.display_name ?? user?.username ?? "?").slice(0, 1).toUpperCase()}
              </span>
              <span className="hidden max-w-32 truncate sm:inline">
                {user?.display_name ?? user?.username}
              </span>
            </button>
            {menuOpen ? (
              <div
                role="menu"
                className="absolute right-3 top-11 z-50 w-56 rounded-xl border border-navy-100 bg-surface p-2 shadow-dropdown"
              >
                <div className="border-b border-navy-100 px-3 py-2">
                  <p className="truncate text-sm font-semibold text-navy-900">
                    {user?.display_name ?? user?.username}
                  </p>
                  <p className="truncate text-xs text-navy-500">{user?.organization}</p>
                  <p className="mt-1 truncate text-[11px] text-navy-400">
                    {(user?.roles ?? []).join(", ") || "no roles"}
                  </p>
                </div>
                <button
                  type="button"
                  role="menuitem"
                  onClick={onLogout}
                  className="mt-1 w-full rounded-lg px-3 py-2 text-left text-sm font-medium text-accent-rose hover:bg-accent-rose/10"
                >
                  Sign out
                </button>
              </div>
            ) : null}
          </div>
        </div>
        <main className="min-w-0 flex-1 overflow-x-hidden px-4 py-6 sm:px-6 lg:px-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
