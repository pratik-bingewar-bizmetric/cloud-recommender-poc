import { Suspense, lazy } from "react";
import { Routes, Route, Navigate } from "react-router-dom";
import { ProtectedRoute } from "./ProtectedRoute";
import { LoginRoute } from "../pages/LoginRoute";
import { OAuthCallbackRoute } from "../pages/OAuthCallbackRoute";
import { NotFoundPage } from "../pages/NotFoundPage";

const HomePage = lazy(() => import("../pages/HomePage").then((m) => ({ default: m.HomePage })));
const UiKitPage = lazy(() => import("../pages/UiKitPage").then((m) => ({ default: m.UiKitPage })));
const ArchitectPage = lazy(() =>
  import("../pages/ArchitectPage").then((m) => ({ default: m.ArchitectPage })),
);
const InventoryPage = lazy(() =>
  import("../pages/InventoryPage").then((m) => ({ default: m.InventoryPage })),
);
const MonitoringPage = lazy(() =>
  import("../pages/MonitoringPage").then((m) => ({ default: m.MonitoringPage })),
);
const ComparePage = lazy(() =>
  import("../pages/ComparePage").then((m) => ({ default: m.ComparePage })),
);
const ConfigurationPage = lazy(() =>
  import("../pages/ConfigurationPage").then((m) => ({ default: m.ConfigurationPage })),
);
const DatabricksPage = lazy(() =>
  import("../pages/DatabricksPage").then((m) => ({ default: m.DatabricksPage })),
);
const FinOpsPage = lazy(() =>
  import("../pages/FinOpsPage").then((m) => ({ default: m.FinOpsPage })),
);
const ConnectionsPage = lazy(() =>
  import("../pages/ConnectionsPage").then((m) => ({ default: m.ConnectionsPage })),
);
const AwsPage = lazy(() => import("../pages/AwsPage").then((m) => ({ default: m.AwsPage })));
const AccessRequestsPage = lazy(() =>
  import("../pages/AccessRequestsPage").then((m) => ({ default: m.AccessRequestsPage })),
);
const SettingsPage = lazy(() =>
  import("../pages/SettingsPage").then((m) => ({ default: m.SettingsPage })),
);

function RouteFallback() {
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex min-h-[40vh] items-center justify-center p-8 text-sm text-slate-500"
    >
      Loading view…
    </div>
  );
}

export function AppRoutes() {
  return (
    <Suspense fallback={<RouteFallback />}>
      <Routes>
        <Route path="/login" element={<LoginRoute />} />
        <Route path="/auth/callback" element={<OAuthCallbackRoute />} />
        <Route path="/auth/microsoft/callback" element={<OAuthCallbackRoute />} />

        <Route element={<ProtectedRoute />}>
          <Route path="/" element={<Navigate to="/connections" replace />} />
          <Route path="/dashboard" element={<HomePage />} />
          <Route path="/architect" element={<ArchitectPage />} />
          <Route path="/inventory" element={<InventoryPage />} />
          <Route path="/monitoring" element={<MonitoringPage />} />
          <Route path="/compare" element={<ComparePage />} />
          <Route path="/configuration" element={<ConfigurationPage />} />
          <Route path="/databricks" element={<DatabricksPage />} />
          <Route path="/finops" element={<FinOpsPage />} />
          <Route path="/connections" element={<ConnectionsPage />} />
          <Route path="/aws" element={<AwsPage />} />
          <Route path="/access-requests" element={<AccessRequestsPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/ui-kit" element={<UiKitPage />} />
        </Route>

        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </Suspense>
  );
}
