import { Navigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { LoadingState } from "../components/LoadingState";
import { AppShell } from "../layouts/AppShell";
import { ActiveCloudContextProvider } from "../context/ActiveCloudContext";
import { RefreshCoordinatorProvider } from "../lib/refreshCoordinator";

// Gate for the authenticated application. The refresh coordinator and active-cloud context are
// mounted ONLY when authenticated, so no presence lease or provider work can start before a
// successful login (ACTIVE_SESSION_ONLY + "no ingestion before authentication").
export function ProtectedRoute() {
  const { status } = useAuth();
  if (status === "checking") return <LoadingState label="Restoring session…" />;
  if (status === "unauthenticated") return <Navigate to="/login" replace />;
  return (
    <ActiveCloudContextProvider>
      <RefreshCoordinatorProvider>
        <AppShell />
      </RefreshCoordinatorProvider>
    </ActiveCloudContextProvider>
  );
}
